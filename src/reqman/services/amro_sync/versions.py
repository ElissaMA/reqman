"""AMRO 三域同步编排 — 飞机 / 工作包 / 工卡版本（只读、零快照）

所有 AMRO 调用经 connectors.amro.query_plugin（只读白名单 + 限速 + JSONL 审计）；
长任务由 run_query 包成 daemon 线程并写 QUERY_STATUS 内存态（running/done/error）；
全局查询互斥（try_begin_query）保证一次只跑一个 AMRO 查询，不排队。
"""
from __future__ import annotations

import asyncio
import io
import logging
from datetime import datetime
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx

# OUTPUT_DIR 通过包级属性运行时取值，以便测试 monkeypatch amro_sync.OUTPUT_DIR 生效
from reqman.services import amro_sync

from ...config import (
    AMRO_CARD_FLEET,
    CATEGORIES,
    CATEGORY_ORDER,
    CHECK_TEMPLATE_FILE,
)
from ...utils.template_cache import load_template
from ..connectors import amro
from ..reminder_generator import COL_MAP
from ..work_package_matcher import is_cancelled_item

logger = logging.getLogger(__name__)

BJ = ZoneInfo("Asia/Shanghai")

AMRO_FLA_PLUGIN = "TD_JC_NRCJC_LIST"

from .packages import build_package_label
from .query_runner import get_last_query_result, get_query_status, run_query, save_last_query_result


def _wd(row: dict | None) -> str:
    return str((row or {}).get("WRITE_DATE", "")).strip()


def _clean_text(v) -> str:
    """改版类文本清洗：None → ''，\\r\\n/\\r → \\n，去首尾空白。"""
    if v is None:
        return ""
    return str(v).replace("\r\n", "\n").replace("\r", "\n").strip()


# 四族工卡「修订内容」来源字段不同（2026-12-18 实测）：
#   定检 CSC / 飞机维护 FLA → HIGHLIGHT（页面列名「修订内容」）
#   EO / QEC-ER             → SUPPLE_INFO（EO 页「补充信息」；QEC/ER 页「修订记录」）
# 改版原因四族统一为 REV_REASON。
_REV_CONTENT_FIELD = {"CSC": "HIGHLIGHT", "FLA": "HIGHLIGHT",
                      "EO": "SUPPLE_INFO", "QEC": "SUPPLE_INFO"}


def _rev_fields(code: str, row: dict | None) -> tuple[str, str]:
    """从 AMRO 行取 (改版原因, 修订内容)，按工卡家族选字段并清洗；缺失为空串。"""
    row = row or {}
    fam = _family_of(code)
    candidates = ("HIGHLIGHT", "SUPPLE_INFO")
    preferred = _REV_CONTENT_FIELD.get(fam)
    if preferred:
        candidates = (preferred,) + tuple(c for c in candidates if c != preferred)
    content = ""
    for key in candidates:
        value = _clean_text(row.get(key))
        if value:
            content = value
            break
    return _clean_text(row.get("REV_REASON")), content


def _family_of(code: str) -> str:
    """工卡所属权威源家族：CSC=定检，FLA=飞机维护，EO=EO工卡，QEC=QEC/ER。

    前缀兼容实际数据（如 CSCA* 归入 CSC 族）。非四家族 / 空 → 空串。
    """
    code = str(code).strip().upper()
    if code.startswith("CSC"):
        return "CSC"
    if code.startswith("FLA"):
        return "FLA"
    if code.startswith("EOJC"):
        return "EO"
    if code.startswith(("QECJC", "ERJC")):
        return "QEC"
    return ""



def _is_in_scope(code: str) -> bool:
    """仅四权威源家族参与版本检查（其余/DP 跳过，不查不判作废）。"""
    return bool(_family_of(code))


def _bucket_text(items: list[dict], label: str) -> str:
    """摘要桶文案：`改版 5 张（发动机 2、机体 3）`；桶为空返回空串（零值省略）。

    专业顺序：CATEGORY_ORDER（发动机/机体/电子）→ CATEGORIES（特检/支援）→ 其余（如 其他）。
    """
    n = len(items)
    if not n:
        return ""
    by_cat: dict[str, int] = {}
    for it in items:
        cat = str(it.get("category", "")).strip() or "其他"
        by_cat[cat] = by_cat.get(cat, 0) + 1
    order = list(CATEGORY_ORDER) + [c for c in CATEGORIES if c not in CATEGORY_ORDER]
    ordered = sorted(by_cat, key=lambda c: (order.index(c) if c in order else len(order), c))
    detail = "、".join(f"{c} {by_cat[c]}" for c in ordered)
    return f"{label} {n} 张（{detail}）"


def _version_summary(revised: list[dict], new_added: list[dict], cancelled: list[dict],
                     checked_n: int, unchecked_note: str = "") -> str:
    """两处版本检查共用的基础摘要：改版/新增/作废按专业细分（零值省略）+ 检查总数 + 未检查说明。

    revised/new_added/cancelled 为报告条目列表（含 category 字段）；
    unchecked_note 为 `_unchecked_note` 产出（不含前置逗号），无未检查时传空。
    """
    parts = [t for t in (_bucket_text(revised, "改版"),
                         _bucket_text(new_added, "新增"),
                         _bucket_text(cancelled, "作废")) if t]
    parts.append(f"检查总数 {checked_n} 张")
    text = "，".join(parts)
    if unchecked_note:
        text += f"，{unchecked_note}"
    return text



def _unchecked_note(skipped_dp: int, skipped_other: int, skipped_not_in_store: int = 0,
                    skipped_cancelled: int = 0) -> str:
    """未检查项的原因说明（DP 项目 / 其他工卡 / 未录入主库 / 已作废），无跳过返回空串。"""
    total = skipped_dp + skipped_other + skipped_not_in_store + skipped_cancelled
    if not total:
        return ""
    parts = []
    if skipped_dp:
        parts.append(f"DP 项目 {skipped_dp} 张")
    if skipped_other:
        parts.append(f"其他工卡 {skipped_other} 张")
    if skipped_not_in_store:
        parts.append(f"未录入主库 {skipped_not_in_store} 张")
    if skipped_cancelled:
        parts.append(f"已作废 {skipped_cancelled} 张")
    return f"未检查 {total} 张（{'、'.join(parts)}）"



def _group_by_category(rows: list[dict]) -> list[tuple[str, list[dict]]]:
    """按专业分组（发动机→机体→电子→其他，稳定顺序）—— 与提醒单分专业同构。

    排序优先级统一取自 config.CATEGORY_ORDER（单一来源）。
    """
    grouped: dict[str, list[dict]] = {}
    for r in rows:
        cat = str(r.get("category", "")).strip() or "其他"
        grouped.setdefault(cat, []).append(r)
    return [(c, grouped[c]) for c in sorted(grouped, key=lambda c: (CATEGORY_ORDER.get(c, 99), c))]



def _ymd_date(ts: str) -> str:
    """时间戳 YYYY-MM-DD[_HH-MM-SS] 或 YYYYMMDD[_HHMMSS] → 统一日期 2026-09-01（非法输入返回空串）。"""
    ts = (ts or "").strip()
    d = ts.split("_")[0].replace("-", "")
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 and d.isdigit() else ""



def build_version_report_excel(report: dict, title_label: str = "",
                               finished_date: str = "") -> bytes:
    """改版清单 Excel —— 以专用模板《工卡改版清单》输出（两处检查共用）。

    模板（assets/check_template.xlsx）结构：行1 标题（A1:C1 合并）、行2 专业表头
    （A 电子 / B 发动机 / C 机体，深绿白字）、行3+ 数据区（已删飞机信息块与图例，
    每列预置绿底）。条目从行 3 起按专业列堆叠，同列先改版、再新增、最后作废——每个
    条目单单元格五段：工卡号 / 工卡名称（黑字）/ 标记（按类型着色）/ 改版原因 / 修订内容。
    标记行：改版=旧→新、新增=新增 <日期>、作废=作废；第 3 段配色：新增=红、改版=蓝、
    作废=黑（宋体 11），第 4、5 段统一黑字。「改版原因：」「修订内容：」空值也输出空标签行；
    这两行按当前列宽最多各占 2 个显示行（超出 42 字+…截断），保留原绿底 / 对齐 / wrap_text。
    不按工卡组聚合（每张改版工卡一条）、不去重（文本相同也各自输出）。
    """
    from openpyxl.cell.rich_text import CellRichText, InlineFont, TextBlock
    from openpyxl.styles import Alignment

    def _date_span(wd: str) -> str:
        return (wd or "").strip()[:10]

    label_part = f"（{title_label}）" if title_label else ""
    title = f"工卡改版清单{label_part}检查日期{finished_date}"

    wb = load_template(CHECK_TEMPLATE_FILE)
    ws = wb["改版清单"]
    ws["A1"] = title

    # 模板预置容量必须在写入前记录：ws.cell(row=..., column=...) 即使只读取也会
    # 把 max_row 抬高到该行，若拿 ws.max_row 当上限，`row > ws.max_row` 恒假（护栏失效）。
    TEMPLATE_MAX_ROW = ws.max_row
    _next_row_cursor: dict[int, int] = {}

    def _next_row(ws, col: int, start: int = 3) -> int:
        """找到该列数据区下一个空行（从 start 起）；超出模板预置容量报错。"""
        row = max(start, _next_row_cursor.get(col, start))
        while ws.cell(row=row, column=col).value not in (None, ""):
            row += 1
        if row > TEMPLATE_MAX_ROW:
            raise RuntimeError(
                f"改版清单容量超限：第 {col} 列数据已超出模板预置 {TEMPLATE_MAX_ROW} 行，"
                "请清理历史输出或扩大模板预置范围。")
        _next_row_cursor[col] = row
        return row

    # 单元格三行：工卡号 / 工卡名称（黑）/ 标记（分类型色）。仅第三行着色。
    # 第三行标记配色：新增=红、改版=蓝、作废=黑。
    BLACK = InlineFont(rFont="宋体", sz=11, color="FF000000")
    RED = InlineFont(rFont="宋体", sz=11, color="FFFF0000")
    BLUE = InlineFont(rFont="宋体", sz=11, color="FF0000FF")

    # 列宽约 50.6 ≈ 24 个汉字/行，用于行高与内容行数估算
    CHARS_PER_LINE = 24
    # 新增的「改版原因」「修订内容」两行按当前列宽最多各占 2 个显示行（形式上 5 段）
    EXTRA_MAX_CHARS = CHARS_PER_LINE * 2
    ELLIPSIS = "…"

    def _wrapped_lines(text: str) -> int:
        return max(1, -(-len(str(text or "")) // CHARS_PER_LINE))

    def _extra_line(label: str, value) -> str:
        """组装新增行，并按当前列宽限制为最多 2 个显示行（超出截断补 …）。

        值内换行折叠为单空格（否则无法保证 2 行）；空值也保留「标签：」空值行。
        """
        text = " ".join(str(value or "").replace("\r\n", "\n").replace("\r", "\n").split())
        room = EXTRA_MAX_CHARS - len(label)
        if len(text) > room:
            text = text[:room - 1].rstrip() + ELLIPSIS
        return label + text

    def write_entries(rows: list[dict], *, color, with_dates: bool, prefix: str = "") -> None:
        for cat, items in _group_by_category(rows):
            col = COL_MAP.get(cat)
            if col is None:   # 特检/支援/其他：与提醒单一致不输出
                continue
            for it in items:
                cell = ws.cell(row=_next_row(ws, col), column=col)
                code = str(it.get("task_code", ""))
                name = str(it.get("task_name", ""))
                # 换行符附在非空白文本末尾：openpyxl 只在 text.strip() 非空时写
                # xml:space="preserve"，独立的 "\n" 文本块会被 Excel/WPS 裁掉导致不换行。
                seq: list = [
                    TextBlock(BLACK, code + "\n"),
                    TextBlock(BLACK, name + "\n"),
                ]
                mark = ""
                if with_dates:
                    old, new = _date_span(it.get("old_wd", "")), _date_span(it.get("new_wd", ""))
                    if old and new:
                        mark = f"{old}→{new}"
                    elif new:
                        mark = new
                    else:
                        mark = old
                    if prefix and mark:
                        mark = f"{prefix} {mark}"
                else:
                    mark = prefix or "作废"
                if mark:
                    seq.append(TextBlock(color, mark + "\n"))
                # 第 4、5 段：改版原因 / 修订内容（空值也保留空标签行；最多各占 2 个显示行）
                reason_line = _extra_line("改版原因：", it.get("revision_reason", ""))
                content_line = _extra_line("修订内容：", it.get("revision_content", ""))
                seq.append(TextBlock(BLACK, reason_line + "\n"))
                seq.append(TextBlock(BLACK, content_line))
                cell.value = CellRichText(*seq)
                # 保留模板原有对齐，仅强制换行（不整体替换模板样式）
                base = cell.alignment
                cell.alignment = Alignment(horizontal=base.horizontal,
                                           vertical=base.vertical,
                                           wrap_text=True)
                # 行高按实际内容行数：工卡号 + 名称 + 标记 + 改版原因 + 修订内容
                # 名称长文本仍完整输出并自动换行（不截断）；新增两行已限 ≤2 行
                total_lines = (_wrapped_lines(code) + _wrapped_lines(name)
                               + _wrapped_lines(mark) + _wrapped_lines(reason_line)
                               + _wrapped_lines(content_line))
                ws.row_dimensions[cell.row].height = max(45, total_lines * 15)

    write_entries(report.get("revised", []), color=BLUE, with_dates=True)
    write_entries(report.get("new_added", []), color=RED, with_dates=True, prefix="新增")
    write_entries(report.get("cancelled", []), color=BLACK, with_dates=False)
    # A1 长标题（含工作包标签+日期）：模板 25.5pt 可能不足，按长度抬高
    ws.row_dimensions[1].height = max(25.5, 18 * (1 + len(title) // 60))
    # 打印范围按实际最后写入行设置，避免 4996 行空白页
    last_used = max((c.row for row in ws.iter_rows(min_row=3) for c in row
                     if c.value not in (None, "")), default=2)
    ws.print_area = f"改版清单!$A$1:$C${max(last_used + 1, 3)}"
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    buf.seek(0)
    return buf.getvalue()



def start_full_version_check(store, session_store, output_dir) -> bool:
    """启动全量检查工卡版本后台任务。返回 False = 已有查询在跑（全局互斥，不排队）。

    检测到 AMRO 查无的工卡只进报告（待人工确认），不自动作废。
    """
    def job():
        cookies = (session_store.load() or {}).get("cookies", {})

        async def _inner():
            async with amro.amro_client() as client:
                rep = await full_version_check(store, client, cookies)
            ts = datetime.now(BJ).strftime("%Y-%m-%d_%H-%M-%S")
            filename = f"amro_full_version_report_{ts}.xlsx"
            (output_dir / filename).write_bytes(
                build_version_report_excel(rep, title_label="全量",
                                           finished_date=_ymd_date(ts)))
            # 落盘自检：报告文件必须真实存在才允许写摘要，防止"新摘要+旧文件"
            if not (output_dir / filename).is_file():
                raise RuntimeError(f"改版清单写入失败：{filename}")
            rep["filename"] = filename
            return rep

        rep = asyncio.run(_inner())
        text = _version_summary(rep["revised"], rep["new_added"], rep["cancelled"],
                                rep["checked"],
                                _unchecked_note(rep["skipped_dp"], rep["skipped_other"]))
        save_last_query_result("full_version", "全量检查工卡版本", text,
                               download_url=f"/card/amro-version-report?file={rep['filename']}",
                               output_dir=output_dir, file=rep["filename"],
                               data={"cancelled_items": rep["cancelled"]})
        return {"revised": len(rep["revised"]), "new_added": len(rep["new_added"]),
                "cancelled": len(rep["cancelled"]),
                "cancelled_items": rep["cancelled"],
                "checked": rep["checked"], "filename": rep["filename"],
                "skipped_dp": rep["skipped_dp"], "skipped_other": rep["skipped_other"],
                "skipped_total": rep["skipped_total"], "text": text}

    return run_query("full_version", "全量检查工卡版本", job)



def start_package_version_check(store, session_store, package_id: str, pkg_data: dict) -> bool:
    """启动逐包工卡版本检查后台任务。返回 False = 已有查询在跑（全局互斥，不排队）。

    长任务（逐卡直查 EO/NRC 约 2 分钟/50 张）移出请求线程，前端轮询
    get_query_status("package_version") 获取进度，避免 gunicorn 120s 杀请求。
    检测到 AMRO 查无的工卡只进报告（待人工确认），不自动作废。
    """
    label = build_package_label(pkg_data) or package_id
    cookies = (session_store.load() or {}).get("cookies", {})
    finished_date = datetime.now(BJ).strftime("%Y-%m-%d")

    def job():
        task_codes = list(dict.fromkeys(
            it.get("task_code") for it in pkg_data.get("all_items", [])
            if it.get("task_code") and not is_cancelled_item(it)))

        async def _inner():
            async with amro.amro_client() as client:
                return await check_cards_against_amro(store, client, cookies, task_codes)

        report = asyncio.run(_inner())
        filename = f"amro_pkg_version_report_{package_id}.xlsx"
        (amro_sync.OUTPUT_DIR / filename).write_bytes(build_version_report_excel(
            report, title_label=build_package_label(pkg_data, with_date=True) or package_id,
            finished_date=finished_date))
        if not (amro_sync.OUTPUT_DIR / filename).is_file():
            raise RuntimeError(f"改版清单写入失败：{filename}")
        text = _version_summary(report["revised"], report["new_added"], report["cancelled"],
                                report["checked"],
                                _unchecked_note(report["skipped_dp"], report["skipped_other"],
                                                report["skipped_not_in_store"],
                                                report["skipped_cancelled"]))
        summary = {"revised": len(report["revised"]), "new_added": len(report["new_added"]),
                   "cancelled": len(report["cancelled"]),
                   "cancelled_items": report["cancelled"],
                   "checked": report["checked"], "filename": filename, "text": text,
                   "skipped_cancelled": report["skipped_cancelled"],
                   "skipped_total": report["skipped_total"]}
        save_last_query_result(
            "package_version", "检查工作包工卡版本",
            f"版本检查完成（{label}）：{text}（预览页可下载改版清单）",
            download_url=f"/generate/package-version-report?package_id={package_id}",
            output_dir=amro_sync.OUTPUT_DIR, file=filename,
            data={"cancelled_items": report["cancelled"]})
        return summary

    return run_query("package_version", "检查工作包工卡版本", job,
                     extra={"package_id": package_id, "label": label})



def pending_cancel_confirmations(key: str, active_codes: set[str]) -> list[dict]:
    """待人工确认作废清单（页面常驻确认入口用）。

    内存态（QUERY_STATUS，同进程刷新可恢复）优先，服务重启后回退持久化文件
    （last_query_<key>.json 的 data.cancelled_items）；只保留仍是在用工卡的条目——
    已确认作废的卡不在 active_codes 中，自然从清单消失，无需清理状态。
    """
    items = (get_query_status(key).get("summary") or {}).get("cancelled_items")
    if items is None:
        items = ((get_last_query_result(key).get("data") or {}).get("cancelled_items"))
    return [i for i in (items or []) if i.get("task_code") in active_codes]



def start_inventory_query(svc, staged_path: Path, output_stem: str,
                         warning_thresholds: dict | None = None,
                         warning_pns: list | None = None,
                         store=None) -> bool:
    """启动库存查询后台任务。返回 False = 已有查询在跑（全局互斥，不排队）。

    ≥1s 节流下大需求单（>50 件号）仍可能接近 gunicorn 120s 请求超时，故移出请求线程，
    前端轮询 get_query_status("inventory_query") 获取进度/结果，避免请求被杀死。
    staged_path 为请求内持久化的上传暂存，job 内 finally 清理（请求结束不得删除）。
    warning_thresholds/warning_pns/store 用于把预警库件号纳入查询并回写缓存库存。
    """

    def job():
        try:
            _dest, filename, result = svc.run_query(
                staged_path, output_stem=output_stem,
                warning_thresholds=warning_thresholds,
                warning_pns=warning_pns, store=store,
            )
        finally:
            try:
                staged_path.unlink(missing_ok=True)
            except OSError:
                logger.warning("清理库存上传暂存失败: %s", staged_path)
        summary = (f"查询完成：共 {result.total} 件号，成功 {result.success}，"
                   f"失败 {result.fail}，标红 {result.shortage}，标黄 {result.warning}")
        save_last_query_result(
            "inventory_query", "查询库存", summary,
            download_url=f"/inventory/download?file={quote(filename)}", output_dir=amro_sync.OUTPUT_DIR,
        )
        return {"filename": filename, "total": result.total, "success": result.success,
                "fail": result.fail, "shortage": result.shortage, "warning": result.warning}

    return run_query("inventory_query", "查询库存", job)

async def _pull_smjc_versions(client, cookies, *, fetch=None) -> dict[str, dict]:
    """拉定检例行卡（SMJC）版本清单 → {task_code: row}。

    WRITE_DATE 零缺失（amro-research 实测）；fleet=AMRO_CARD_FLEET 服务端过滤
    （2026-09-01 实测 1319→745，约 2 页秒级）。EO/其他卡版本由
    TD_JC_ALL_GET_ENTITY_BY_JCNO 逐卡直查（_get_entity_by_jcno），不再全量拉
    EOJC 深分页（2026-09-03 教训：深分页延迟逐页递增不可控，击穿 150s 超时，
    全量 12 页约 12 分钟亦慢于逐卡）。
    """
    fetch = fetch or amro.fetch_all_pages
    rows = await fetch(client, cookies, "TD_JC_SMJC_LIST",
                       {"status": "ISSUED", "jcStatus": "Y", "rows": 500,
                        "fleet": AMRO_CARD_FLEET}, timeout=150)
    return {code: row for row in rows
            if (code := str(row.get("JC_NO", "")).strip())}



async def _pull_amro_family(client, cookies, plugin, form, prefixes, *, fetch=None) -> dict[str, dict]:
    """通用实时全量拉取某 AMRO 端点 → {task_code: row}（fleet 已在 form 内过滤）。

    prefix 过滤避免邻族误并入（如 EOJC 端点也会带回 QECJC/ERJC）。拉取异常由调用方
    回退逐卡 _get_entity_by_jcno，避免误判作废。
    """
    fetch = fetch or amro.fetch_all_pages
    rows = await fetch(client, cookies, plugin, dict(form), timeout=150)
    return {code: row for row in rows
            if (code := str(row.get("JC_NO", "")).strip())
            and code.startswith(prefixes)}


# 飞机维护工卡（FLA）批量端点：已实时只读探测确认（code=200、返回 FLA* 前缀、fleet=A320 过滤 646→356），
# 已加入 READONLY_PLUGINS 白名单（见 connectors/amro.py），FLA 族走全量拉取。



async def _get_entity_by_jcno(client, cookies, jcno, *, query=None) -> dict | None:
    """TD_JC_ALL_GET_ENTITY_BY_JCNO 按卡号直查工卡实体 → row（查无返回 None）。

    单次 0.25~0.34s（2026-09-01 amro-research 实测）；定检 CSCA-* 与 EOJC-* 两族通用。
    响应 data 为单对象 dict（total 恒 0 属正常）；空 data 视为查无此卡。
    """
    query = query or amro.query_plugin
    body = await query(client, cookies, "TD_JC_ALL_GET_ENTITY_BY_JCNO", {"jcno": str(jcno)})
    data = body.get("data") if isinstance(body, dict) else None
    return data if isinstance(data, dict) and data else None


async def _get_list_row_by_jcno(client, cookies, plugin, code, *, query=None) -> dict | None:
    """列表端点按卡号服务端过滤取精确行（带改版字段）→ row 或 None。

    统一先带 fleet=AMRO_CARD_FLEET(A320) 机队过滤、再按工卡号查。
    jcNo 是模糊过滤，可能命中别的卡或同卡号的历史版本，故要求 JC_NO 精确相等；
    冻结状态过滤为 ISSUED + jcStatus=Y（当前发布版）。
    """
    query = query or amro.query_plugin
    body = await query(client, cookies, plugin, {
        "fleet": AMRO_CARD_FLEET, "jcNo": str(code),
        "status": "ISSUED", "jcStatus": "Y", "rows": 20,
    })
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, list):
        return None
    target = str(code).strip()
    for r in data:
        if not isinstance(r, dict) or str(r.get("JC_NO", "")).strip() != target:
            continue
        status = str(r.get("STATUS", "")).upper()
        if not status or status == "ISSUED":
            return r
    return None


async def _get_eojc_row_by_list(client, cookies, code, *, query=None) -> dict | None:
    """EO 工卡按卡号走 EOJC 列表端点取当前版本行（带 SUPPLE_INFO / REV_REASON）。

    逐卡实体 TD_JC_ALL_GET_ENTITY_BY_JCNO 不返回修订内容（EO 为 SUPPLE_INFO 补充信息）
    与改版原因（REV_REASON）；TD_JC_ALL_EOJC_LIST 带这两个字段且支持 jcNo 服务端过滤
    （实测 0.1~0.2s/次）。同卡号还可能有 STATUS=ARCHIVED 旧版（SUPPLE_INFO 是脏值），
    故必须带 status=ISSUED 并精确匹配 JC_NO；查不到返回 None，由调用方回退实体接口。
    """
    return await _get_list_row_by_jcno(client, cookies, "TD_JC_ALL_EOJC_LIST", code, query=query)


async def _get_smjc_row_by_list(client, cookies, code, *, query=None) -> dict | None:
    """定检 CSC 工卡按卡号走 SMJC 列表端点取行（带 HIGHLIGHT / REV_REASON）。

    用于 SMJC 全量拉取失败后的回退：逐卡实体同样缺改版字段，而列表端点支持
    jcNo 服务端过滤（实测 0.2s/次）。
    """
    return await _get_list_row_by_jcno(client, cookies, "TD_JC_SMJC_LIST", code, query=query)



async def _collect_card_versions(store, client, cookies, codes, *, fetch=None, query=None) -> dict[str, dict]:
    """按卡号收集 AMRO 版本行（实时四端点，全量/逐包两处共用）。

    定检 CSC* → SMJC 全量拉；飞机维护 FLA* → FLA 端点全量拉（未确认前回退逐卡）；
    QEC/ER（QECJC*/ERJC*）→ EOJC 端点全量拉；EO（EOJC*）→ 对候选集存在的号逐卡走
    EOJC 列表端点按卡号过滤（带改版原因/修订内容；实体接口无这两字段）。
    非四家族 / DP 不进 versions。各端点均先按 fleet=A320 机队过滤。
    全量拉取失败 → 该家族回退逐卡：CSC 优先 SMJC 列表按卡号过滤（带改版字段），
    再兜底实体 _get_entity_by_jcno；FLA/QEC 实体已带改版字段，直接逐卡实体。
    """
    wanted = {str(c).strip() for c in codes if str(c).strip()}
    fam: dict[str, set[str]] = {"CSC": set(), "FLA": set(), "QEC": set(), "EO": set()}
    for c in wanted:
        f = _family_of(c)
        if f:
            fam[f].add(c)
    versions: dict[str, dict] = {}

    async def _fallback_per_card(codes_in: set[str]) -> None:
        for code in sorted(codes_in):
            row = await _get_entity_by_jcno(client, cookies, code, query=query)
            if row is not None:
                versions[code] = row

    async def _fallback_list_then_entity(codes_in: set[str], list_lookup) -> None:
        """列表端点按卡号过滤取行（带改版字段）；查不到再回退实体接口（不误判作废）。"""
        for code in sorted(codes_in):
            row = await list_lookup(code)
            if row is None:
                row = await _get_entity_by_jcno(client, cookies, code, query=query)
            if row is not None:
                versions[code] = row

    if fam["CSC"]:
        try:
            versions.update(await _pull_smjc_versions(client, cookies, fetch=fetch))
        except (httpx.HTTPError, ValueError, RuntimeError):
            await _fallback_list_then_entity(
                fam["CSC"], lambda c: _get_smjc_row_by_list(client, cookies, c, query=query))
    if fam["FLA"]:
        # FLA 端点待实时只读探测确认后加入 amro.READONLY_PLUGINS；未确认前直走逐卡（不误判作废）。
        if AMRO_FLA_PLUGIN in getattr(amro, "READONLY_PLUGINS", frozenset()):
            try:
                versions.update(await _pull_amro_family(
                    client, cookies, AMRO_FLA_PLUGIN,
                    {"rows": 500, "fleet": AMRO_CARD_FLEET}, ("FLA",), fetch=fetch))
            except (httpx.HTTPError, ValueError, RuntimeError):
                await _fallback_per_card(fam["FLA"])
        else:
            await _fallback_per_card(fam["FLA"])
    if fam["QEC"]:
        try:
            versions.update(await _pull_amro_family(
                client, cookies, "TD_JC_ALL_QECJC_LIST",
                {"rows": 500, "fleet": AMRO_CARD_FLEET}, ("QECJC", "ERJC"), fetch=fetch))
        except (httpx.HTTPError, ValueError, RuntimeError):
            await _fallback_per_card(fam["QEC"])
    if fam["EO"]:
        await _fallback_list_then_entity(
            fam["EO"], lambda c: _get_eojc_row_by_list(client, cookies, c, query=query))
    return versions



def _apply_card_row(card: dict, row: dict | None) -> tuple[str, dict, dict]:
    """对一张在范围内、未作废的卡，用 AMRO 行做版本判定并给出待写字段。

    返回 (kind, updates, extra)：
      kind: "revised" | "new_added" | "unchanged" | "skip"
      updates: 写回卡片的字段（只含实际变化的）；未变更但改版文本需刷新时也非空
      extra: 报告条目附带的 old_wd / new_wd / revision_reason / revision_content
    比对规则沿用现状：WRITE_DATE 与 card.write_date 的日期部分不同即改版；
    原库无编写日期 → 新增（不算改版）；AMRO 无日期 → skip（不动字段）。
    """
    code = str(card.get("task_code", "")).strip()
    new_wd = _wd(row)
    if not new_wd:
        return "skip", {}, {}
    old_wd = str(card.get("write_date", "")).strip()
    reason, content = _rev_fields(code, row)
    extra = {"old_wd": old_wd, "new_wd": new_wd,
             "revision_reason": reason, "revision_content": content}
    text_updates = {}
    if card.get("revision_reason", "") != reason:
        text_updates["revision_reason"] = reason
    if card.get("revision_content", "") != content:
        text_updates["revision_content"] = content
    if not old_wd:
        return "new_added", {"write_date": new_wd, **text_updates}, extra
    if new_wd[:10] != old_wd[:10]:
        return "revised", {"write_date": new_wd, **text_updates}, extra
    return "unchanged", text_updates, extra


async def full_version_check(store, client, cookies, *, fetch=None, query=None) -> dict:
    """全库版本检查：库内卡逐一比对 AMRO 编写日期。

    仅四权威源家族（CSC/FLA/EO/QEC-R）参与比对，其余（含 DP 项目）跳过不比对、不报作废。
    checked = 参与比对的四家族卡数。已作废卡不参与检查。
    检测到 AMRO 查无 → 仅记入报告 cancelled（待人工确认），不自动作废。
    """
    all_cards = [c for c in store.get_all() if not c.get("cancelled")]
    versions = await _collect_card_versions(store, client, cookies,
                                            [c.get("task_code", "") for c in all_cards],
                                            fetch=fetch, query=query)
    revised, new_added, cancelled = [], [], []
    write_date_updates = {}
    checked = 0
    skipped_dp = skipped_other = 0
    for card in all_cards:
        code = card.get("task_code", "").strip()
        if not _is_in_scope(code):
            # 未检查分类：DP 项目不在 AMRO 清单体系；其余为前缀不属于四家族的其他工卡
            if code.upper().startswith("DP"):
                skipped_dp += 1
            else:
                skipped_other += 1
            continue
        checked += 1
        row = versions.get(code)
        if row is None:
            # AMRO 查无 → 待人工确认作废（不自动标记）
            cancelled.append({"task_code": code,
                              "task_name": card.get("task_name", ""),
                              "category": card.get("category", "")})
            continue
        kind, updates, extra = _apply_card_row(card, row)
        if kind == "skip":
            continue
        if kind in ("revised", "new_added"):
            write_date_updates[card["id"]] = updates
            entry = {"task_code": code,
                     "task_name": card.get("task_name", ""),
                     "category": card.get("category", ""),
                     "old_wd": extra["old_wd"], "new_wd": extra["new_wd"],
                     "revision_reason": extra["revision_reason"],
                     "revision_content": extra["revision_content"]}
            (revised if kind == "revised" else new_added).append(entry)
        elif updates:
            # 未变更：仅同步改版原因/修订内容（不改编写日期）
            write_date_updates[card["id"]] = updates
    if write_date_updates:
        # 自动批量刷新：不写操作日志、不刷"新建/编辑时间"（变化以改版清单输出为准）
        store.bulk_update(write_date_updates, log=False, touch=False)
    return {"revised": revised, "new_added": new_added, "cancelled": cancelled, "checked": checked,
            "skipped_dp": skipped_dp, "skipped_other": skipped_other,
            "skipped_total": skipped_dp + skipped_other}



async def check_cards_against_amro(store, client, cookies, task_codes, *, fetch=None, query=None) -> dict:
    """包级版本检查：拉清单 → 对指定工卡比对 AMRO 编写日期 → {revised, cancelled, checked, skipped_*}。

    仅处理卡库已存在的卡（包内新卡由人工前置入主库，不进版本报告）；
    已作废卡不参与检查（独立计入"已作废"，不与"未录入主库"混淆）。
    检测到 AMRO 查无 → 仅记入报告 cancelled（待人工确认），不自动作废。
    取数复用 _collect_card_versions（四家族实时取数：CSC 走 SMJC 全量拉、FLA 走 FLA 端点、
    QEC-R 走 EOJC 端点全量拉、EO 按卡号直查）；仅四家族参与比对，其余按原因计入未检查：
    DP 项目 / 其他工卡（前缀不属于四家族）/ 未录入主库（四家族但卡库无记录）/ 已作废。
    """
    all_codes = list(dict.fromkeys(str(c).strip() for c in task_codes if str(c).strip()))
    wanted = {c for c in all_codes if _is_in_scope(c)}
    skipped_dp = sum(1 for c in all_codes if c.upper().startswith("DP"))
    skipped_other = len(all_codes) - len(wanted) - skipped_dp
    versions = await _collect_card_versions(store, client, cookies, wanted,
                                            fetch=fetch, query=query)
    every_card = store.get_all(include_cancelled=True)
    all_cards = {c.get("task_code", ""): c for c in every_card if not c.get("cancelled")}
    cancelled_in_store = {c.get("task_code", "") for c in every_card if c.get("cancelled")}
    revised, new_added, cancelled = [], [], []
    write_date_updates = {}
    checked = 0
    skipped_not_in_store = 0
    skipped_cancelled = 0
    for code in sorted(wanted):
        if code in cancelled_in_store:
            skipped_cancelled += 1   # 库级已作废：无需比对，独立归类
            continue
        card = all_cards.get(code)
        if card is None:
            skipped_not_in_store += 1
            continue
        checked += 1
        row = versions.get(code)
        if row is None:
            # AMRO 查无 → 待人工确认作废（不自动标记）
            cancelled.append({"task_code": code,
                              "task_name": card.get("task_name", ""),
                              "category": card.get("category", "")})
            continue
        kind, updates, extra = _apply_card_row(card, row)
        if kind == "skip":
            continue
        if kind in ("revised", "new_added"):
            write_date_updates[card["id"]] = updates
            entry = {"task_code": code,
                     "task_name": card.get("task_name", ""),
                     "category": card.get("category", ""),
                     "old_wd": extra["old_wd"], "new_wd": extra["new_wd"],
                     "revision_reason": extra["revision_reason"],
                     "revision_content": extra["revision_content"]}
            (revised if kind == "revised" else new_added).append(entry)
        elif updates:
            # 未变更：仅同步改版原因/修订内容（不改编写日期）
            write_date_updates[card["id"]] = updates
    if write_date_updates:
        # 自动批量刷新：不写操作日志、不刷"新建/编辑时间"（变化以改版清单输出为准）
        store.bulk_update(write_date_updates, log=False, touch=False)
    return {"revised": revised, "new_added": new_added, "cancelled": cancelled, "checked": checked,
            "skipped_dp": skipped_dp, "skipped_other": skipped_other,
            "skipped_not_in_store": skipped_not_in_store,
            "skipped_cancelled": skipped_cancelled,
            "skipped_total": skipped_dp + skipped_other + skipped_not_in_store + skipped_cancelled}

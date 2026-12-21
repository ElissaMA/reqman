"""参考手册 PDF 导出主流程（本地执行）。

用法（由网页 ReqManManuals:// 协议自动唤起，也可手工运行）：
    python tools/airnav_pdf/main.py --server http://8.137.15.167 \
        --package <uuid> --category 发动机

流程：拉取清 -> 登录 AirNavX -> 按 URL 逐页（清洗 → 打开 → 选机 → Print）-> 落盘 -> 打包 ZIP。
仅导出当前页，不展开子链接；不做 PDF 内容校验。
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import threading
import time
from pathlib import Path

import httpx

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
# manual_chapter 与服务器共用同一份源码：
#   配置包内 -> 与 main.py 同目录（打包时已拷入）
#   仓库内   -> 位于 src/reqman/services/
_services = _HERE.parents[1] / "src" / "reqman" / "services" if len(_HERE.parents) > 1 else None
if _services and _services.is_dir():
    sys.path.insert(0, str(_services))

from browser import (
    auto_login,
    current_wc,
    download_attachment,
    export_pnr_interchange,
    launch,
    print_document_pdf,
    read_attachments,
    search_document,
    search_page_url,
    select_aircraft,
    wait_task_ready,
)

# 脚本所在目录：仓库内为 tools/airnav_pdf/，配置包解压后为包根目录。
# 不能用 parents[N] 固定上溯——配置包里 main.py 就在根目录，parents[2] 会越界。
TOOL_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT_ROOT = Path.home() / "Desktop"
# 页面导航超时：Playwright 默认 30s，AirNavX 慢时易误判为失败。
NAV_TIMEOUT_MS = 60000
# 兜底登录入口：正常情况下由服务器 /generate/manuals-worklist 下发 airnav_base；
# 此处仅在手工运行且服务器未下发时使用（可用 --airnav-base 覆盖）。
DEFAULT_AIRNAV_BASE = "http://tp3.sichuanair.com:8000/airnavx"

# Airbus AirNavX 站点访问码 —— 公开的站点口令，非用户隐私凭据。
# 内置于此保证配置包「下载即用」：用户解压后无需手工创建 .access_code。
# 环境变量 / .access_code 文件仍可覆盖（临时换码无需改代码）。
BUILTIN_ACCESS_CODE = "airbus123"


def _access_code_candidates() -> list[Path]:
    """凭据文件候选路径，按就近优先排序。

    配置包场景：main.py 与 .access_code 同目录（用户放在包根）。
    仓库场景：.access_code 在仓库根，即 TOOL_DIR 上溯两级。
    两者都覆盖，且不依赖固定层级——避免解压位置不同就找不到。
    """
    paths = [
        TOOL_DIR / ".access_code",                     # 配置包根目录
        TOOL_DIR.parent / ".access_code",              # 上一级
        *[p / ".access_code" for p in list(TOOL_DIR.parents)[:2]],  # 仓库根
    ]
    # 同机已装过 AMRO 登录配置包时可直接复用
    paths += [
        TOOL_DIR.parent / "airnav_research" / ".access_code",
        Path.home() / "airnav_research" / ".access_code",
        Path.home() / ".access_code",
    ]
    seen, out = set(), []
    for p in paths:
        key = str(p)
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def toolkit_version() -> str:
    """配置包根 toolkit_version.txt；源码/旧包无文件时按 dev/未知处理。"""
    try:
        return (TOOL_DIR / "toolkit_version.txt").read_text(encoding="utf-8").strip() or "dev"
    except OSError:
        return "dev"


def fetch_worklist(server: str, package_id: str, category: str) -> dict:
    """从 ReqMan 服务器拉取清单：目标飞机 + 按工卡/工卡组分组的 URL。"""
    url = f"{server.rstrip('/')}/generate/manuals-worklist"
    with httpx.Client(trust_env=False, timeout=30) as client:
        resp = client.get(url, params={"package_id": package_id, "category": category},
                          headers={"X-Requested-With": "XMLHttpRequest",
                                   "X-ReqMan-Local-Tool": "1",
                                   "X-ReqMan-Toolkit-Version": toolkit_version()})
        resp.raise_for_status()
        body = resp.json()
    if not isinstance(body, dict) or not body.get("success"):
        raise SystemExit(f"拉取参考手册清单失败：{body}")
    return body["data"]


def safe_segment(text: str, limit: int = 80) -> str:
    """文件名安全化：去除路径分隔与 Windows 非法字符。"""
    import re

    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", str(text or "")).strip(" ._")
    return (cleaned or "未命名")[:limit]


def _unique_dir(path: Path) -> Path:
    """同日重复导出不覆盖：已存在则加时间后缀（日期后接时分秒）。"""
    if not path.exists():
        return path
    return path.with_name(f"{path.name}_{time.strftime('%H%M%S')}")


# 并发去重：_unique_pdf 的「查重 + 占位」必须在同一把锁内完成。
# 否则两个线程会同时判定「文件不存在」并返回同一路径，后写的静默覆盖先写的
# （实测：同组两份不同章节号但标题相同的手册，并发导出只留下 1 个文件，
#   而进度日志显示两条都成功，用户无法察觉漏了一份）。
_pdf_name_lock = threading.Lock()
_pdf_names_reserved: set[Path] = set()


def _reset_pdf_name_reservations() -> None:
    """每批导出开始前清空占位表，避免长驻进程累积误判。"""
    with _pdf_name_lock:
        _pdf_names_reserved.clear()


def _task_stem(entry: dict, index: int) -> str:
    label = str(entry.get("label") or "").strip()
    chapter = str(entry.get("chapter") or "").strip()
    return safe_segment(label or chapter or f"manual_{index:02d}")


def _duplicate_stem_keys(tasks: list[tuple[Path, dict, int, int]]):
    """返回同组同名输出键集合；这些任务不能按默认文件名做续传跳过。"""
    counts: dict[tuple[Path, str], int] = {}
    for group_dir, entry, index, _seq in tasks:
        key = (group_dir, _task_stem(entry, index))
        counts[key] = counts.get(key, 0) + 1
    duplicate_keys = {key for key, count in counts.items() if count > 1}
    return duplicate_keys, counts


def _unique_pdf(directory: Path, stem: str) -> Path:
    """同目录同名 PDF 去重：加 _2、_3 后缀。线程安全。"""
    with _pdf_name_lock:
        index = 1
        while True:
            name = f"{stem}.pdf" if index == 1 else f"{stem}_{index}.pdf"
            candidate = directory / name
            if candidate not in _pdf_names_reserved and not candidate.exists():
                _pdf_names_reserved.add(candidate)
                return candidate
            index += 1


def _purge_existing(directory: Path, stem: str) -> None:
    """--force 重下前清掉同名旧产物，避免留下 _2/_3 副本让用户难以判断。

    严格限定 stem 本身与「stem_数字」两种形态，不会误删其他手册。
    """
    pattern = re.compile(rf"{re.escape(stem)}(_\d+)?$")
    for path in directory.glob(f"{stem}*.pdf"):
        if pattern.fullmatch(path.stem):
            path.unlink(missing_ok=True)


def _write_reports(out_dir: Path, results: list[dict]) -> None:
    """写 _manifest.csv 与 _failed.log 到输出目录。

    manifest 带 UTF-8 BOM，Excel 直接双击打开不乱码；含类型、章节号、
    附件数、状态与耗时，便于核对与补跑。
    """
    header = ("子文件夹\t类型\t章节号\t标题\t文件\t大小KB\t附件数\t附件文件"
              "\t状态\t耗时ms\t错误\n")
    rows = []
    for rec in results:
        folder = str(Path(rec.get("file") or "").parent) if rec.get("file") else ""
        folder = "" if folder in (".", "") else folder
        rows.append("\t".join([
            folder,
            rec.get("type", ""),
            rec.get("chapter", ""),
            rec.get("label", ""),
            rec.get("file", ""),
            str((rec.get("size") or 0) // 1024),
            str(rec.get("attachments") or 0),
            " ; ".join(rec.get("attachment_files") or []),
            rec.get("status", ""),
            str(rec.get("ms") or 0),
            (rec.get("err") or "").replace("\t", " ").replace("\n", " "),
        ]))
    (out_dir / "_manifest.csv").write_text("\ufeff" + header + "\n".join(rows), encoding="utf-8")

    failed = [r for r in results if r.get("status") == "fail"]
    if failed:
        lines = ["类型\t章节号\t标题\t错误"]
        for r in failed:
            lines.append("\t".join([
                r.get("type", ""), r.get("chapter", ""), r.get("label", ""),
                (r.get("err") or "").replace("\t", " ").replace("\n", " "),
            ]))
        (out_dir / "_failed.log").write_text("\n".join(lines), encoding="utf-8")
    else:
        stale = out_dir / "_failed.log"
        if stale.exists():
            stale.unlink()


def _fmt_duration(seconds: float) -> str:
    """时长人类可读：65s → "1 分 5 秒"。"""
    total = round(max(seconds, 0))
    if total < 60:
        return f"{total} 秒"
    minutes, secs = divmod(total, 60)
    if minutes < 60:
        return f"{minutes} 分 {secs} 秒" if secs else f"{minutes} 分"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} 小时 {minutes} 分"


def _attachment_name(tr_label: str) -> str:
    """附件文件名：去掉 "AIRLINE COMMENT - " 前缀，保留 EB-xxx / MT-xxx 编号。

    例：'AIRLINE COMMENT - EB-A320-32-2021-005-R1' -> 'EB-A320-32-2021-005-R1'
    """
    text = str(tr_label or "").strip()
    for prefix in ("AIRLINE COMMENT - ", "AIRLINE COMMENT-"):
        if text.upper().startswith(prefix.upper()):
            text = text[len(prefix):].strip()
            break
    return safe_segment(text or "附件", limit=120)



def get_access_code() -> str:
    """读取 Access code，按序回退；绝不阻塞等待输入（配置包由协议唤起，无 TTY）。

    查找顺序：环境变量 → 脚本同目录 → 上溯两级 → 同机已存的 airnav_research
    → 内置公开访问码。内置值保证「解压即用」，用户无需手工配置。
    """
    env_code = os.environ.get("AIRNAV_ACCESS_CODE", "").strip()
    if env_code:
        return env_code

    locations = _access_code_candidates()
    for path in locations:
        if not path.is_file():
            continue
        try:
            code = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if code:
            return code

    # 全部缺失时用内置公开访问码（配置包开箱即用）
    if BUILTIN_ACCESS_CODE:
        return BUILTIN_ACCESS_CODE.strip()

    # 理论上不可达；保留指引以防常量被清空
    tail = (f"（若本机已运行过 AMRO 登录脚本，可直接把其 "
            f"airnav_research\\.access_code 复制到 {locations[0]}）" if locations else "")
    raise SystemExit(
        "未找到 AirNavX Access code。\n"
        "请在其中任一位置创建 .access_code 文件（内容为明文码）：\n"
        + "".join(f"  - {p}\n" for p in locations[:3])
        + "或设置环境变量 AIRNAV_ACCESS_CODE。\n"
        + tail
    )


# 这些阶段失败时页面仍停在搜索页，可原地重搜（无需整页重载）；
# 「文档页未就绪」等则必须重载后重来。
_SEARCH_RETRY_INPLACE = {"搜索无结果", "搜索框未出现"}


def _export_one(page, base_url: str, wc: str, group_dir: Path, entry: dict,
                index: int, force: bool, engine: str = "",
                resume_existing: bool = True) -> dict:
    """导出一份手册（含其 EB/MT 附件），返回结果记录。

    断点续传：手册 PDF 已存在且非空则跳过（除非 force）。
    附件跟随手册一起导出，放在「{标题}_附件/」子目录。
    """
    manual_type = str(entry.get("type") or "").strip().upper()
    chapter = str(entry.get("chapter") or "").strip()
    label = str(entry.get("label") or "").strip()
    stem = safe_segment(label or chapter or f"manual_{index:02d}")
    # 断点续传只适用于唯一名称任务；同名批次可能是不同章节/手册，
    # 默认文件属于另一条任务，不能据此跳过。
    existing = group_dir / f"{stem}.pdf"
    if resume_existing and not force and existing.exists() and existing.stat().st_size > 0:
        return {
            "type": manual_type, "chapter": chapter, "label": label,
            "file": str(existing.relative_to(group_dir.parent)),
            "size": existing.stat().st_size, "attachments": 0,
            "status": "skip", "ms": 0, "err": "",
        }
    if force and resume_existing:
        # 同名批次共享 stem，清理会删掉前一份结果；因此只对唯一续传任务执行 purge。
        _purge_existing(group_dir, stem)
    pdf_path = _unique_pdf(group_dir, stem)

    record = {
        "type": manual_type, "chapter": chapter, "label": label,
        "file": str(pdf_path.relative_to(group_dir.parent)),
        "size": 0, "attachments": 0, "attachment_files": [],
        "status": "fail", "ms": 0, "err": "",
    }
    t0 = time.monotonic()


    from manual_chapter import is_pw_engine, search_keyword
    keyword = search_keyword(chapter, manual_type)
    # PW 发动机的 IPC 在 AirNavX 中为 PIPC：选卡与结果标识由 browser 按 engine 处理
    pw_ipc = manual_type == "IPC" and is_pw_engine(engine)

    try:
        # 导航偶尔因页面状态竞争失败（ERR_ABORTED 等），重试 2 次即可
        last_exc: Exception | None = None
        # 互换性（PNR-IPC）：取 PNR 卡片并打印右侧互换性面板。
        # 流程与文档页不同（不切文档视图、无 PRINT 确认框），故单独走一条路径。
        if manual_type == "PNR-IPC":
            export_pnr_interchange(page, base_url, chapter, wc, pdf_path)
            size = pdf_path.stat().st_size if pdf_path.exists() else 0
            if size <= 0:
                raise RuntimeError("PDF 为空")
            record.update(size=size, status="ok")
            return record

        # 三次尝试。并发下页面会间歇性卡顿，且多数卡在「结果没渲染」：
        #   第 2 次：搜索阶段的失败直接原地重搜（省掉整页重载与 SPA 重新引导）
        #   第 3 次：整页重载后再搜
        # 单份最坏约 45s（3 x 15s），优于原先 2 x 30s 的 60s。
        last_exc: Exception | None = None
        last_stage = ""
        last_took = 0.0
        for attempt in range(1, 4):
            t_try = time.monotonic()
            try:
                doc_item = search_document(
                    page, base_url, keyword, manual_type, chapter, wc=wc,
                    reload=(attempt != 2 or last_stage not in _SEARCH_RETRY_INPLACE),
                    engine=engine if pw_ipc else "",
                )
                if not wait_task_ready(page, 15000):
                    raise RuntimeError("文档页未就绪")
                last_exc = None
                break
            except Exception as exc:  # noqa: BLE001 - 瞬时失败，重试
                last_exc = exc
                last_stage = getattr(exc, "stage", "")
                last_took = time.monotonic() - t_try
                print(f"   [重试] 第 {attempt}/3 次失败（{last_stage or '未就绪'} "
                      f"{last_took:.1f}s）：{str(exc)[:70]}", flush=True)
            if attempt < 3:
                # 第 3 次调用 search_document 时 reload=True 会自行整页重载，
                # 这里只需退避，避免连续冲击同一页面。
                page.wait_for_timeout(1500 if attempt == 2 else 500)
        if last_exc is not None:
            raise RuntimeError(
                f"{last_stage or '导出失败'}（已重试 3 次，末次 {last_took:.1f}s）："
                f"{last_exc}") from None
        print_document_pdf(page, pdf_path)
        size = pdf_path.stat().st_size if pdf_path.exists() else 0
        if size <= 0:
            raise RuntimeError("PDF 为空")
        record.update(size=size, status="ok")

        # 附件跟随导出
        attachments = read_attachments(page)
        if attachments:
            attach_dir = group_dir / f"{pdf_path.stem}_附件"
            attach_dir.mkdir(parents=True, exist_ok=True)
            ok_count = 0
            att_files: list[str] = []
            for att_index, att in enumerate(attachments):
                name = _attachment_name(att.get("trLabel") or att.get("trId") or "附件")
                # 断点续传：先看默认文件名是否存在。不能先调 _unique_pdf——
                # 它「存在则改名 _2」，返回的路径必然不存在，跳过分支永远不触发。
                existing_att = attach_dir / f"{name}.pdf"
                if not force and existing_att.exists() and existing_att.stat().st_size > 0:
                    ok_count += 1
                    att_files.append(existing_att.name)
                    continue
                if force:
                    _purge_existing(attach_dir, name)
                dest = _unique_pdf(attach_dir, name)
                try:
                    download_attachment(page, base_url, doc_item, wc, att["trId"], dest)
                    ok_count += 1
                    att_files.append(dest.name)
                    # 下载后页面跳到附件页；只有还有下一个附件时才需要回文档页，
                    # 否则纯属多跑一次搜索（5-8s）。
                    if att_index < len(attachments) - 1:
                        doc_item = search_document(page, base_url, keyword, manual_type,
                                                   chapter, wc=wc)
                        wait_task_ready(page, 30000)
                except Exception as exc:  # noqa: BLE001 - 单个附件失败不影响手册
                    record["err"] += f"附件 {name} 失败: {str(exc)[:60]}; "
            record["attachments"] = ok_count
            record["attachment_files"] = att_files
    except Exception as exc:  # noqa: BLE001 - 单份失败继续下一份
        record["err"] = (record["err"] + str(exc))[:200]
        # 失败截图：定位「页面未就绪」这类问题，一张图胜过错误文本
        shot = group_dir / f"_error_{stem}.png"
        try:
            page.screenshot(path=str(shot))
            record["err"] += f"（截图 {shot.name}）"
        except Exception as shot_exc:  # noqa: BLE001 - 截图失败不影响主流程
            print(f"   [截图] 失败：{str(shot_exc)[:60]}", flush=True)
    record["ms"] = int((time.monotonic() - t0) * 1000)
    return record


def _bootstrap(page, airnav_base: str, code: str,
               aircraft: tuple[str, str, str], attempts: int = 3) -> str:
    """准备一个工作页面：登录 → 进搜索页 → 选机。瞬时失败自动重试。

    这段此前没有任何保护，一次 page.goto 超时就会让整个线程 0 产出，
    并经 fut.result() 把异常抛到 export_category，导致**整批任务中断**
    （实测用户场景：AirNavX 瞬时抖动 30s，40 份全部作废且无 manifest）。
    """
    msn, reg, fsn = aircraft
    # 登录只做一次：会话在浏览器上下文里，重试时无需重复登录
    # （此前每次重试都调 auto_login，多花 ~17s 且可能触发风控）。
    auto_login(page, airnav_base, code)

    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            page.goto(search_page_url(airnav_base), wait_until="domcontentloaded",
                      timeout=NAV_TIMEOUT_MS)
            # 不固定 sleep：select_aircraft 内部用定位器等下拉渲染完成
            select_aircraft(page, msn, reg, fsn)
            # 选机后 URL 带 tailNumber；后续每份手册都要带上它回搜索页，
            # 否则导出的 PDF 页脚机号为空（用户报的"未选定飞机号"）。
            wc = current_wc(page)
            if "tailNumber" not in wc:
                raise RuntimeError(f"选机后 wc 未包含 tailNumber（当前 {wc!r}）")
            return wc
        except Exception as exc:  # noqa: BLE001 - 网络抖动 / 页面未就绪，重试
            last_error = exc
            print(f"   [启动] 第 {attempt}/{attempts} 次失败：{str(exc)[:90]}", flush=True)
            if attempt < attempts:
                page.wait_for_timeout(2000)
    raise RuntimeError(f"启动失败（已重试 {attempts} 次）：{last_error}")


def _worker(worker_id: int, tasks: list[tuple[Path, dict, int, int]], airnav_base: str,
            code: str, aircraft: tuple[str, str, str], headed: bool, force: bool,
            out_dir: Path, results: list[dict], lock, engine: str = "",
            duplicate_keys: set[tuple[Path, str]] | None = None) -> None:
    """一个工作线程：独立 Playwright + 浏览器，按切片处理任务。

    Playwright 同步 API 不是线程安全的，因此每个线程必须持有自己的
    playwright 实例；共享 context 会在并发导航时抛 ERR_ABORTED。
    线程级异常在此兜底：把本线程未完成的任务标记为 fail，
    不让异常逃逸到 export_category（否则一份超时会让整批作废）。
    """
    from playwright.sync_api import sync_playwright

    done_seqs: set[int] = set()

    def mark_all_failed(reason: str) -> None:
        """线程整体失败：把尚未完成的任务标记为 fail，保证汇总完整。"""
        with lock:
            for _group_dir, entry, _index, seq in tasks:
                if seq in done_seqs:
                    continue
                results.append({
                    "type": entry.get("type", ""), "chapter": entry.get("chapter", ""),
                    "label": entry.get("label", ""), "file": "", "size": 0,
                    "attachments": 0, "attachment_files": [],
                    "status": "fail", "ms": 0, "err": reason[:200], "_seq": seq,
                })

    try:
        with sync_playwright() as pw:
            browser = launch(pw, headed=headed)
            context = browser.new_context(viewport={"width": 1600, "height": 1000})
            try:
                page = context.new_page()
                wc = _bootstrap(page, airnav_base, code, aircraft)
                print(f">> [w{worker_id}] 已就绪（{len(tasks)} 份）", flush=True)

                for group_dir, entry, index, seq in tasks:
                    tag = f"[w{worker_id}] {group_dir.name} / {entry.get('label') or entry.get('chapter')}"
                    try:
                        task_stem = _task_stem(entry, index)
                        resume_existing = (group_dir, task_stem) not in (duplicate_keys or set())
                        rec = _export_one(page, airnav_base, wc, group_dir, entry,
                                          index, force, engine,
                                          resume_existing=resume_existing)
                    except Exception as exc:  # noqa: BLE001 - 单份异常不影响整体
                        rec = {"type": entry.get("type", ""), "chapter": entry.get("chapter", ""),
                               "label": entry.get("label", ""), "file": "", "size": 0,
                               "attachments": 0, "status": "fail", "ms": 0, "err": str(exc)[:200]}
                    rec["_seq"] = seq
                    if rec["status"] == "ok":
                        extra = f" +{rec['attachments']} 附件" if rec["attachments"] else ""
                        print(f"   {tag} -> {rec['file']} ({rec['size'] // 1024} KB{extra}) "
                              f"{rec['ms'] // 1000}s", flush=True)
                    elif rec["status"] == "skip":
                        print(f"   {tag} · 已存在跳过", flush=True)
                    else:
                        print(f"   {tag} 失败：{rec['err'][:80]}", flush=True)
                    done_seqs.add(seq)
                    with lock:
                        results.append(rec)
            finally:
                context.close()
                browser.close()
    except Exception as exc:  # noqa: BLE001 - 线程级兜底，避免整批中断
        print(f"   [w{worker_id}] 线程中断：{str(exc)[:100]}", flush=True)
        mark_all_failed(f"线程启动/运行失败：{exc}")


def export_category(worklist: dict, out_dir: Path, headed: bool = False,
                    airnav_base: str = "", concurrency: int = 2,
                    force: bool = False) -> tuple[list[dict], list[str], float]:
    """按章节号并发导出参考手册，返回 (结果记录, 致命错误, 总耗时)。

    并发实现：每个线程持有独立 Playwright 与浏览器（同步 API 非线程安全），
    任务按轮转切分到各线程，互不干扰。
    附件：每份手册的 EB/MT 附件自动带出到「{标题}_附件/」子目录。
    """
    reg, msn, fsn = worklist.get("reg", ""), worklist.get("msn", ""), worklist.get("fsn", "")
    engine = str(worklist.get("engine") or "").strip()
    if not (reg and msn and fsn):
        raise SystemExit(f"飞机信息不完整（reg={reg} msn={msn} fsn={fsn}），请先在 ReqMan 飞机库补全 MSN/FSN")

    code = get_access_code()
    started = time.monotonic()
    _reset_pdf_name_reservations()

    airnav_tasks: list[tuple[Path, dict, int, int]] = []
    material_tasks: list[tuple[Path, dict, int, int]] = []
    for group in worklist["groups"]:
        group_dir = out_dir / safe_segment(group.get("name") or "未命名")
        group_dir.mkdir(parents=True, exist_ok=True)
        for index, entry in enumerate(group.get("manuals") or [], 1):
            # 末位为全局序号：并发完成顺序不定，靠它还原稳定行序
            seq = len(airnav_tasks) + len(material_tasks)
            if str(entry.get("type") or "").strip().upper() == "MAT":
                material_tasks.append((group_dir, entry, index, seq))
            else:
                airnav_tasks.append((group_dir, entry, index, seq))

    tasks = airnav_tasks
    duplicate_keys, _stem_counts = _duplicate_stem_keys(tasks)
    total = len(tasks)
    if total == 0 and not material_tasks:
        return [], [], 0.0
    # 磁盘预检：已导出的先归类，避免无谓启动浏览器（断点续传的主要收益）
    if not force:
        pending: list[tuple[Path, dict, int, int]] = []
        pre_skipped: list[dict] = []
        for group_dir, entry, index, seq in tasks:
            stem = _task_stem(entry, index)
            existing = group_dir / f"{stem}.pdf"
            is_duplicate_name = (group_dir, stem) in duplicate_keys
            if not is_duplicate_name and existing.exists() and existing.stat().st_size > 0:
                pre_skipped.append({
                    "type": entry.get("type", ""), "chapter": entry.get("chapter", ""),
                    "label": entry.get("label", ""),
                    "file": str(existing.relative_to(out_dir)),
                    "size": existing.stat().st_size, "attachments": 0,
                    "attachment_files": [], "status": "skip", "ms": 0, "err": "", "_seq": seq,
                })
            else:
                # 同名任务全部进入导出，由 _unique_pdf 分配 _2/_3，不能按首个 PDF 续传跳过。
                pending.append((group_dir, entry, index, seq))
        if pre_skipped:
            print(f">> {len(pre_skipped)} 份已存在，跳过；待导出 {len(pending)} 份", flush=True)
        tasks = pending
        total = len(tasks)
    else:
        pre_skipped = []

    import threading
    from concurrent.futures import ThreadPoolExecutor

    results: list[dict] = []
    lock = threading.Lock()
    fatal: list[str] = []
    aircraft = (msn, reg, fsn)

    if total:
        workers = max(1, min(concurrency, total))
        print(f">> AirNavX 任务 {total} 份，并发 {workers}", flush=True)

        # 轮转切分，尽量均衡
        slices: list[list[tuple[Path, dict, int, int]]] = [[] for _ in range(workers)]
        for i, task in enumerate(tasks):
            slices[i % workers].append(task)

        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [
                pool.submit(_worker, wid + 1, slices[wid], airnav_base, code, aircraft,
                            headed, force, out_dir, results, lock, engine, duplicate_keys)
                for wid in range(workers)
            ]
            for fut in futures:
                try:
                    fut.result()
                except Exception as exc:  # noqa: BLE001 - 单线程异常不影响其余线程
                    print(f">> [并发] 某线程异常退出：{str(exc)[:100]}", flush=True)

    # 材料号：不走 AirNavX；AMRO 未登录时由导出模块返回明确提示，不影响 PDF 结果
    if material_tasks:
        print(f">> 材料号 AMRO 截图 {len(material_tasks)} 项", flush=True)
        try:
            from amro_material import export_material_entries
            mat_results = export_material_entries(
                worklist, material_tasks, headed=headed, force=force)
        except Exception as exc:  # noqa: BLE001 - 材料号流程整体异常也要落 manifest
            mat_results = [{
                "type": e.get("type", "MAT"), "chapter": str(e.get("chapter") or ""),
                "label": str(e.get("label") or ""), "file": "", "size": 0,
                "attachments": 0, "attachment_files": [], "status": "fail",
                "ms": 0, "err": f"AMRO 材料号查询失败：{str(exc)[:160]}", "_seq": seq,
            } for _g, e, _i, seq in material_tasks]
        results.extend(mat_results)

    # 按任务序号还原稳定行序，便于两次结果对比
    merged = pre_skipped + results
    merged.sort(key=lambda r: r.get("_seq", 0))
    return merged, fatal, time.monotonic() - started


def parse_protocol_url(raw: str) -> dict:
    """解析 ReqManManuals://host/?package=<id>&category=<专业>。

    协议 URL 由网页生成，主机名即 ReqMan 服务器地址；category 可能被 URL 编码。
    """
    from urllib.parse import parse_qsl, unquote, urlsplit

    if not raw:
        return {}
    parts = urlsplit(raw if "://" in raw else "ReqManManuals://" + raw)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    host = parts.netloc or ""
    return {
        "server": f"http://{host}" if host else "",
        "package": unquote(query.get("package", "")).strip(),
        "category": unquote(query.get("category", "")).strip(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="按专业导出 AirNavX 参考手册 PDF（本地执行）")
    parser.add_argument("--protocol-url", default="", help="ReqManManuals:// 协议原始 URL（网页唤起时使用）")
    parser.add_argument("--server", default="", help="ReqMan 服务器地址")
    parser.add_argument("--package", default="", help="工作包 package_id")
    parser.add_argument("--category", default="", help="专业：发动机/机体/电子/特检/支援")
    parser.add_argument("--out", default="", help="输出根目录（默认桌面）")
    parser.add_argument("--airnav-base", default="",
                        help="AirNavX 站点根地址（默认用服务器下发值，仅手工调试时才需指定）")
    parser.add_argument("--concurrency", type=int, default=2,
                        help="并发数（默认 2；机器性能好可设 3，弱则设 1）")
    parser.add_argument("--force", action="store_true",
                        help="强制重下已存在的 PDF（默认跳过，实现断点续传）")
    parser.add_argument("--headed", action="store_true", help="有头调试")
    args = parser.parse_args()

    protocol = parse_protocol_url(args.protocol_url)
    server = protocol.get("server") or args.server or "http://127.0.0.1:5001"
    package_id = protocol.get("package") or args.package
    category = protocol.get("category") or args.category
    if not package_id or not category:
        parser.error("缺少 --package / --category（或提供 --protocol-url）")

    worklist = fetch_worklist(server, package_id, category)
    toolkit_info = worklist.get("toolkit") or {}
    if toolkit_info.get("update_available"):
        print("\n[配置工具包更新] " + str(toolkit_info.get("message") or "配置工具包有更新，请重新下载配置工具包。"))
        print("下载地址：" + server.rstrip("/") + str(toolkit_info.get("download_url") or "/toolkit/setup-package") + "\n", flush=True)
    # AirNavX 地址优先服务器下发，其次命令行，最后兜底常量
    airnav_base = (worklist.get("airnav_base") or args.airnav_base
                   or DEFAULT_AIRNAV_BASE).rstrip("/")
    reg = worklist.get("reg", "")
    stamp = time.strftime("%Y-%m-%d")
    stem = f"定检参考手册（{reg} {worklist.get('package', '')} {category}）{stamp}"
    out_root = Path(args.out).expanduser() if args.out else DEFAULT_OUTPUT_ROOT
    out_root.mkdir(parents=True, exist_ok=True)
    # 直接输出文件夹（不打包 ZIP）：同名已存在则加时间后缀，不覆盖旧结果
    out_dir = _unique_dir(out_root / stem)
    out_dir.mkdir(parents=True, exist_ok=True)
    total = sum(len(g.get("manuals") or g.get("urls") or []) for g in worklist["groups"])

    print("=" * 60)
    print(f"  工作包 : {worklist.get('package', '')}")
    print(f"  专业   : {category}")
    print(f"  飞机   : {worklist.get('reg')}（MSN {worklist.get('msn')} / FSN {worklist.get('fsn')}）")
    print(f"  AirNavX: {airnav_base}")
    print(f"  分组   : {len(worklist['groups'])} 个，共 {total} 个手册")
    print(f"  输出   : {out_dir.name}")
    print("=" * 60)

    try:
        results, _fatal, elapsed = export_category(
            worklist, out_dir, headed=args.headed, airnav_base=airnav_base,
            concurrency=args.concurrency, force=args.force)
    except BaseException as exc:  # noqa: BLE001 - 含 SystemExit/KeyboardInterrupt，
        # 兜底目标是「无论如何都留下 manifest 供排查」，故捕获 BaseException
        
        print(f"\n>> 导出中断：{str(exc)[:200]}")
        _write_reports(out_dir, [])
        print(f">> 已写入空 manifest 供排查：{out_dir}")
        return 1

    success = sum(1 for r in results if r["status"] == "ok")
    skipped = sum(1 for r in results if r["status"] == "skip")
    failed = sum(1 for r in results if r["status"] == "fail")
    attachments = sum(r.get("attachments") or 0 for r in results)
    errors = [f"{r['label'] or r['chapter']}：{r['err']}" for r in results
              if r["status"] == "fail" and r.get("err")]
    _write_reports(out_dir, results)

    print()
    print("=" * 60)
    if success or skipped:
        print(f">> 完成：成功 {success}，跳过 {skipped}，失败 {failed}")
        print(f">> 输出目录：{out_dir}")
    else:
        print(f">> 全部失败（{failed} 个），未生成任何手册")
    print(f">> 手册数量：{success + skipped} 份"
          + (f"（其中附件 {attachments} 份）" if attachments else ""))
    print(f">> 总用时：{_fmt_duration(elapsed)}")
    if success:
        print(f">> 平均用时：{_fmt_duration(elapsed / success)}/份")
    if failed:
        print(f">> 失败清单：{out_dir / '_failed.log'}")
    print("=" * 60)

    if errors:
        print("\n>> 以下手册未能导出：")
        for line in errors:
            print(f"   - {line}")

    if success:
        try:
            os.startfile(str(out_dir))
        except (AttributeError, OSError):
            print(f">> 请手动打开输出目录：{out_dir}")
        # 部分成功仍视为完成（退出码 0），失败明细已列出，避免 BAT 误报「未完成」
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

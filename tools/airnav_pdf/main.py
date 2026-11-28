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
import shutil
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))

from browser import (
    auto_login,
    launch,
    print_capture,
    render_pdf,
    select_aircraft,
    wait_task_ready,
)
from urlclean import clean_url, is_airnav_url

# 脚本所在目录：仓库内为 tools/airnav_pdf/，配置包解压后为包根目录。
# 不能用 parents[N] 固定上溯——配置包里 main.py 就在根目录，parents[2] 会越界。
TOOL_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT_ROOT = Path.home() / "Desktop"
# 兜底登录入口：正常情况下由服务器 /generate/manuals-worklist 下发 airnav_base；
# 此处仅在手工运行且服务器未下发时使用（可用 --airnav-base 覆盖）。
DEFAULT_AIRNAV_BASE = "http://tp3.sichuanair.com:8000/airnavx"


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


def fetch_worklist(server: str, package_id: str, category: str) -> dict:
    """从 ReqMan 服务器拉取清单：目标飞机 + 按工卡/工卡组分组的 URL。"""
    url = f"{server.rstrip('/')}/generate/manuals-worklist"
    with httpx.Client(trust_env=False, timeout=30) as client:
        resp = client.get(url, params={"package_id": package_id, "category": category},
                          headers={"X-Requested-With": "XMLHttpRequest"})
        resp.raise_for_status()
        body = resp.json()
    if not isinstance(body, dict) or not body.get("success"):
        raise SystemExit(f"拉取参考手册清单失败：{body}")
    return body["data"]


def safe_segment(text: str, limit: int = 60) -> str:
    """文件名安全化：去除路径分隔与 Windows 非法字符。"""
    import re

    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", str(text or "")).strip(" ._")
    return (cleaned or "未命名")[:limit]


def _unique_dir(path: Path) -> Path:
    """同日重复导出不覆盖：已存在则加时间后缀（日期后接时分秒）。"""
    if not path.exists():
        return path
    return path.with_name(f"{path.name}_{time.strftime('%H%M%S')}")


def _unique_pdf(directory: Path, stem: str) -> Path:
    """同目录同名 PDF 去重：加 _2、_3 后缀。"""
    candidate = directory / f"{stem}.pdf"
    if not candidate.exists():
        return candidate
    index = 2
    while True:
        candidate = directory / f"{stem}_{index}.pdf"
        if not candidate.exists():
            return candidate
        index += 1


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


def pdf_stem(label: str, url: str, index: int) -> str:
    """PDF 文件名：优先参考手册备注(label) → URL 章节号 → 序号。"""
    name = safe_segment(label or "", limit=80)
    if name and name != "未命名":
        return name
    import re

    item = ""
    for seg in urlsplit(url).query.split("&"):
        if seg.startswith("itemId="):
            item = seg.split("=", 1)[1]
            break
    match = re.search(r"(\d{2}-\d{2}-\d{2}-\d{3}-\d{3}-[A-Z]\d*)", item)
    return match.group(1) if match else f"manual_{index:02d}"


def get_access_code() -> str:
    """读取 Access code，按序回退；绝不阻塞等待输入（配置包由协议唤起，无 TTY）。

    查找顺序：环境变量 → 脚本同目录 → 上溯两级 → 同机已存的 airnav_research。
    全部缺失时明确报错并给出手工创建指引，而不是 getpass 挂起。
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

    # 就近写入一份，供下次直接命中（失败不影响本次报错）
    target = locations[0]
    raise SystemExit(
        "未找到 AirNavX Access code。\n"
        "请在其中任一位置创建 .access_code 文件（内容为明文码）：\n"
        + "".join(f"  - {p}\n" for p in locations[:3])
        + f"或设置环境变量 AIRNAV_ACCESS_CODE。\n"
        f"（若本机已运行过 AMRO 登录脚本，可直接把其 "
        f"airnav_research\\.access_code 复制到 {target}）"
    )


def export_category(worklist: dict, out_dir: Path, headed: bool = False,
                    airnav_base: str = "") -> tuple[int, int, list[str], list[float]]:
    """逐 URL 导出 PDF，返回 (成功数, 失败数, 失败明细, 各份耗时秒)。

    airnav_base 为 AirNavX 站点根地址（由服务器下发或命令行指定）；
    登录必须走该入口拿会话 Cookie —— 直接打开文档 URL 同样会被 Access code 拦截。
    """
    reg, msn, fsn = worklist.get("reg", ""), worklist.get("msn", ""), worklist.get("fsn", "")
    if not (reg and msn and fsn):
        raise SystemExit(f"飞机信息不完整（reg={reg} msn={msn} fsn={fsn}），请先在 ReqMan 飞机库补全 MSN/FSN")

    code = get_access_code()
    success = failed = 0
    errors: list[str] = []
    scratch = tempfile.mkdtemp(prefix="airnav_manuals_")

    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = launch(pw, headed=headed)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        try:
            auto_login(page, airnav_base, code)
            print(f">> 登录完成，目标飞机 {reg}（MSN {msn} / FSN {fsn}）", flush=True)

            groups = worklist["groups"]
            total = sum(len(g.get("manuals") or g.get("urls") or []) for g in groups)
            done = 0
            timings: list[float] = []
            for group in groups:
                # 文件夹名：独立工卡用中文 task_name，工卡组用组名
                group_dir = out_dir / safe_segment(group.get("name") or "未命名", limit=80)
                group_dir.mkdir(parents=True, exist_ok=True)
                entries = group.get("manuals") or [{"url": u, "label": ""} for u in group.get("urls") or []]
                for index, entry in enumerate(entries, 1):
                    raw_url = entry.get("url") if isinstance(entry, dict) else str(entry)
                    label_text = entry.get("label", "") if isinstance(entry, dict) else ""
                    done += 1
                    tag = f"[{done}/{total}] {group.get('name', '')} #{index}"
                    if not is_airnav_url(raw_url):
                        failed += 1
                        errors.append(f"{tag}：非 AirNavX 地址")
                        print(f"   {tag} 跳过：非 AirNavX 地址", flush=True)
                        continue
                    url = clean_url(raw_url)
                    t_one = time.monotonic()
                    try:
                        page.goto(url, wait_until="domcontentloaded")
                        if not wait_task_ready(page):
                            raise RuntimeError("页面未就绪")
                        select_aircraft(page, msn, reg, fsn)
                        html = print_capture(page, airnav_base + "/",
                                             full_msn=(msn, reg, fsn))
                        target = _unique_pdf(group_dir, pdf_stem(label_text, raw_url, index))
                        size = render_pdf(html, target, scratch)
                        success += 1
                        timings.append(time.monotonic() - t_one)
                        print(f"   {tag} -> {target.name} ({size // 1024} KB) "
                              f"{timings[-1]:.0f}s", flush=True)
                    except SystemExit as exc:
                        # 适用性校验失败、凭据缺失等致命错误：立即中止，
                        # 不能当成单页失败继续（否则每页都会失败且用户看不到根因）
                        errors.append(f"{tag}：{exc}")
                        print(f"   {tag} 致命错误，中止导出：{exc}", flush=True)
                        raise
                    except (RuntimeError, OSError) as exc:
                        failed += 1
                        errors.append(f"{tag}：{exc}")
                        print(f"   {tag} 失败：{exc}", flush=True)
        finally:
            context.close()
            browser.close()
            shutil.rmtree(scratch, ignore_errors=True)

    return success, failed, errors, timings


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
    parser.add_argument("--headed", action="store_true", help="有头调试")
    args = parser.parse_args()

    protocol = parse_protocol_url(args.protocol_url)
    server = protocol.get("server") or args.server or "http://127.0.0.1:5001"
    package_id = protocol.get("package") or args.package
    category = protocol.get("category") or args.category
    if not package_id or not category:
        parser.error("缺少 --package / --category（或提供 --protocol-url）")

    worklist = fetch_worklist(server, package_id, category)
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
    total = sum(len(g.get("manuals") or g.get("urls") or []) for g in worklist["groups"])

    print("=" * 60)
    print(f"  工作包 : {worklist.get('package', '')}")
    print(f"  专业   : {category}")
    print(f"  飞机   : {worklist.get('reg')}（MSN {worklist.get('msn')} / FSN {worklist.get('fsn')}）")
    print(f"  AirNavX: {airnav_base}")
    print(f"  分组   : {len(worklist['groups'])} 个，共 {total} 个手册")
    print(f"  输出   : {out_dir.name}")
    print("=" * 60)

    started = time.monotonic()
    success, failed, errors, _timings = export_category(
        worklist, out_dir, headed=args.headed, airnav_base=airnav_base)
    elapsed = time.monotonic() - started

    print()
    print("=" * 60)
    if success:
        print(f">> 完成：成功 {success}，失败 {failed}")
        print(f">> 输出目录：{out_dir}")
    else:
        print(f">> 全部失败（{failed} 个），未生成任何手册")

    # 统计：数量 / 总用时 / 平均用时（平均按成功份数，失败不计入以免拉偏）
    print(f">> 手册数量：{success} 份")
    print(f">> 总用时：{_fmt_duration(elapsed)}")
    if success:
        print(f">> 平均用时：{_fmt_duration(elapsed / success)}/份")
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

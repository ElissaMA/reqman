"""AMRO 件号库存管理：材料号只读查询并截图（参考手册导出的 MAT 条目）。

不做库存批量查询/Excel 回填；不使用持久化浏览器配置。AMRO 会话只来自本次 worklist
下发的内存 cookies，浏览器上下文关闭后即失效。未登录时不打开浏览器，由调用方记录提示。
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from urllib.parse import urlsplit

AMRO_WEB_ORIGIN = "https://me.sichuanair.com"
AMRO_WEB_HOME_URL = f"{AMRO_WEB_ORIGIN}/views/home.shtml"
AMRO_INVENTORY_URL = f"{AMRO_WEB_ORIGIN}/views/mmpartNumber/mm_partnumber_list.shtml"
NOT_LOGGED_ERR = "AMRO 未登录：如需导出材料号，请先完成 AMRO 登录后重新导出参考手册"


def amro_entry_url(base: str | None) -> str:
    """把服务端/旧包传入的 AMRO 地址归一化为已登录 SPA 首页。

    站点根 ``/`` 与 ``/login.shtml`` 是登录外壳；有效 Cookie 直接访问也会显示登录窗口。
    ``/views/home.shtml`` 是 AMRO 登录脚本与网页端使用的应用入口。
    """
    raw = str(base or "").strip()
    if not raw:
        return AMRO_WEB_HOME_URL
    if "://" not in raw:
        raw = AMRO_WEB_ORIGIN + "/" + raw.lstrip("/")
    try:
        parts = urlsplit(raw)
    except ValueError:
        return AMRO_WEB_HOME_URL
    if not parts.scheme or not parts.netloc:
        return AMRO_WEB_HOME_URL
    if parts.netloc.lower().endswith("sichuanair.com"):
        path = (parts.path or "").rstrip("/")
        if path in ("", "/login.shtml"):
            return f"{parts.scheme}://{parts.netloc}/views/home.shtml"
    return raw


def _safe(text: str, limit: int = 80) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", str(text or "").strip(" ._"))
    return (cleaned or "未命名")[:limit]


def _png_name(chapter: str) -> str:
    return f"材料号_{_safe(chapter)}.png"


def _rel(group_dir: Path, path: Path) -> str:
    try:
        return str(path.relative_to(group_dir.parent))
    except Exception:  # noqa: BLE001 - 相对路径失败时回退完整路径
        return str(path)


def _record(group_dir: Path, entry: dict, seq: int, *, status: str, file: str = "",
            size: int = 0, err: str = "", ms: int = 0) -> dict:
    return {
        "type": entry.get("type", "MAT"),
        "chapter": str(entry.get("chapter") or "").strip(),
        "label": str(entry.get("label") or "").strip(),
        "file": file,
        "size": size,
        "attachments": 0,
        "attachment_files": [],
        "status": status,
        "ms": ms,
        "err": err[:200],
        "_seq": seq,
    }


def not_logged_results(entries: list[tuple]) -> list[dict]:
    return [
        _record(group_dir, entry, seq, status="fail", err=NOT_LOGGED_ERR)
        for group_dir, entry, _index, seq in entries
    ]


def _normalize_cookies(cookies) -> list[dict]:
    if isinstance(cookies, dict):
        cookie_items = [{"name": name, "value": value} for name, value in cookies.items()]
    else:
        cookie_items = list(cookies or [])
    out = []
    for c in cookie_items:
        if not isinstance(c, dict) or not c.get("name") or c.get("value") is None:
            continue
        same = c.get("sameSite")
        if same not in ("Strict", "Lax", "None"):
            same = "Lax"
        item = {
            "name": str(c["name"]),
            "value": str(c["value"]),
            "domain": c.get("domain") or ".sichuanair.com",
            "path": c.get("path") or "/",
            "secure": bool(c.get("secure", True)),
            "httpOnly": bool(c.get("httpOnly", False)),
            "sameSite": same,
        }
        if same == "None":
            item["secure"] = True
        out.append(item)
    return out


def _is_login_page(page) -> bool:
    try:
        url = page.url or ""
        if "login.shtml" in url or url.rstrip("/").endswith("/login"):
            return True
        # AMRO 登录框可能位于 iframe；只检查顶层 page.locator 会漏检。
        # 不使用正文“登 录/LOGIN”宽泛匹配：AMRO 内部页也可能有登录/退出字样。
        for frame in page.frames:
            try:
                frame_url = frame.url or ""
                if "login.shtml" in frame_url or frame_url.rstrip("/").endswith("/login"):
                    return True
                if frame.locator("input[type='password']").first.is_visible(timeout=250):
                    return True
            except Exception:  # noqa: BLE001, S112 - frame 切换/无密码框均视为非登录表单
                continue
        return False
    except Exception:  # noqa: BLE001 - 登录态探测失败按未登录处理
        return False


AMRO_INVENTORY_PATH = "/views/mmpartNumber/mm_partnumber_list.shtml"
AMRO_INVENTORY_URL = f"{AMRO_WEB_ORIGIN}{AMRO_INVENTORY_PATH}"
MENU_CLICK_TIMEOUT_MS = 8000
MENU_EXPAND_WAIT_MS = 500
INVENTORY_READY_TIMEOUT_S = 15


def _inventory_frame(page):
    """返回菜单打开后已初始化的件号库存管理 iframe；直接打开内容页时 EasyUI 可能不初始化。"""
    for frame in page.frames:
        try:
            url = frame.url or ""
            if AMRO_INVENTORY_PATH in url and frame.locator("#I_MATER_NO_FLEET").count() > 0:
                return frame
        except Exception:  # noqa: BLE001, S112 - frame 切换/加载中可忽略
            continue
    return None


def _frame_diagnostics(page) -> dict:
    """失败时记录安全的页面/frame 上下文；不读取 Cookie、密码或业务响应值。"""
    diag = {
        "url": "",
        "title": "",
        "ready_state": "",
        "login_page": False,
        "frames": [],
        "menu_counts": {},
    }
    try:
        diag["url"] = page.url or ""
    except Exception:  # noqa: BLE001, S110
        pass
    try:
        diag["title"] = page.title() or ""
    except Exception:  # noqa: BLE001, S110
        pass
    try:
        diag["ready_state"] = page.evaluate("document.readyState") or ""
    except Exception:  # noqa: BLE001, S110
        pass
    try:
        diag["login_page"] = _is_login_page(page)
    except Exception:  # noqa: BLE001
        diag["login_page"] = False
    try:
        diag["frames"] = [f.url or "" for f in page.frames]
    except Exception:  # noqa: BLE001, S110
        pass
    for name, locator in (
        ("menu_link", page.locator("a.J_menuItem[href*='mm_partnumber_list']")),
        ("hangcai_business", page.get_by_text("航材业务", exact=False)),
        ("inventory_text", page.get_by_text("件号库存管理", exact=False)),
    ):
        try:
            diag["menu_counts"][name] = locator.count()
        except Exception:  # noqa: BLE001
            diag["menu_counts"][name] = -1
    return diag


def _open_inventory_frame(page, timeout_ms: int = INVENTORY_READY_TIMEOUT_S * 1000):
    existing = _inventory_frame(page)
    if existing is not None:
        return existing

    started = time.monotonic()
    deadline = started + timeout_ms / 1000

    def remaining_ms(default_ms: int) -> int:
        left_s = deadline - time.monotonic()
        if left_s <= 0:
            return 200
        return max(200, min(default_ms, int(left_s * 1000)))

    menu_item = page.locator("a.J_menuItem[href*='mm_partnumber_list']").first
    try:
        menu_item.click(timeout=remaining_ms(MENU_CLICK_TIMEOUT_MS))
    except Exception:  # noqa: BLE001 - 航材业务折叠时先展开一级菜单
        try:
            business_menu = page.get_by_text("航材业务", exact=False).first
            business_menu.wait_for(state="visible", timeout=remaining_ms(MENU_CLICK_TIMEOUT_MS))
            business_menu.click(timeout=remaining_ms(MENU_CLICK_TIMEOUT_MS))
            page.wait_for_timeout(min(MENU_EXPAND_WAIT_MS, remaining_ms(MENU_EXPAND_WAIT_MS)))
            menu_item.wait_for(state="visible", timeout=remaining_ms(MENU_CLICK_TIMEOUT_MS))
            menu_item.click(timeout=remaining_ms(MENU_CLICK_TIMEOUT_MS))
        except Exception:  # noqa: BLE001 - 最后退回旧的文字菜单点击
            try:
                text_menu = page.get_by_text("件号库存管理", exact=False).first
                text_menu.wait_for(state="visible", timeout=remaining_ms(MENU_CLICK_TIMEOUT_MS))
                text_menu.click(timeout=remaining_ms(MENU_CLICK_TIMEOUT_MS))
            except Exception:  # noqa: BLE001 - 所有菜单入口均不可见/不可点时统一报上下文
                if _is_login_page(page):
                    raise RuntimeError(NOT_LOGGED_ERR)
                diag = _frame_diagnostics(page)
                raise RuntimeError(
                    "AMRO 件号库存管理菜单未加载或不可点击；"
                    f"url={diag['url']} title={diag['title']} ready={diag['ready_state']} "
                    f"login={diag['login_page']} frames={diag['frames']} counts={diag['menu_counts']}"
                )

    last_url = page.url
    while time.monotonic() < deadline:
        frame = _inventory_frame(page)
        if frame is not None:
            try:
                frame.locator("#I_MATER_NO_FLEET + span.textbox.combo").first.wait_for(
                    state="visible", timeout=min(8000, remaining_ms(8000)))
            except Exception:  # noqa: BLE001, S110 - frame 已出现但控件仍在渲染，继续轮询
                pass
            return frame
        last_url = page.url
        page.wait_for_timeout(250)
    if _is_login_page(page):
        raise RuntimeError(NOT_LOGGED_ERR)
    diag = _frame_diagnostics(page)
    raise RuntimeError(
        f"未能从航材业务菜单打开件号库存管理（最后 URL={last_url}）；"
        f"title={diag['title']} ready={diag['ready_state']} login={diag['login_page']} "
        f"frames={diag['frames']} counts={diag['menu_counts']}"
    )


def material_base_code(material_no: str) -> str:
    """去掉人工/旧数据可能带入的机型后缀，combogrid 只按基础材料号远程查询。"""
    text = str(material_no or "").strip()
    return re.sub(r"\s*[（(]\s*A320\s*[）)]\s*$", "", text, flags=re.IGNORECASE).strip()


def _run_material_query(page, material_no: str, out_path: Path, timeout_ms: int = 30000) -> None:
    """在已初始化的 AMRO 件号库存管理 frame 中选择 A320 材料号并查询截图。"""
    frame = _open_inventory_frame(page)
    if "login.shtml" in (frame.url or ""):
        raise RuntimeError(f"AMRO 网页会话未进入件号库存管理（最终 URL={frame.url}），请重新运行 AMRO 登录")

    code = material_base_code(material_no)
    if not code:
        raise RuntimeError("材料号为空")

    wrapper = frame.locator("#I_MATER_NO_FLEET + span.textbox.combo").first
    wrapper.wait_for(state="visible", timeout=15000)
    box = wrapper.locator("input.textbox-text").first
    box.click()
    frame.wait_for_timeout(300)

    selected = False
    last_rows: list[dict] = []
    for _attempt in range(2):
        # EasyUI combogrid 远程查询；键盘逐字输入在无头/慢响应下会被控件重绘打断。
        frame.evaluate(
            """(q) => {
                const $ = window.jQuery;
                const el = $('#I_MATER_NO_FLEET');
                const opts = el.combogrid('options') || {};
                if (opts.keyHandler && typeof opts.keyHandler.query === 'function') {
                    opts.keyHandler.query.call(el[0], q);
                } else {
                    const grid = el.combogrid('grid');
                    const dg = grid && grid.datagrid ? grid.datagrid('options') : null;
                    if (grid && dg) {
                        grid.datagrid('load', Object.assign({ q: q }, dg.queryParams || {}));
                    }
                }
            }""",
            code,
        )

        deadline = time.monotonic() + 12
        while time.monotonic() < deadline and not selected:
            frame.wait_for_timeout(500)
            try:
                rows = frame.evaluate(
                    """() => {
                        const $ = window.jQuery;
                        const grid = $('#I_MATER_NO_FLEET').combogrid('grid');
                        const dg = grid && grid.datagrid ? grid.datagrid('getRows') : [];
                        return (dg || []).map(r => ({
                            APPL_CODE: r.APPL_CODE || '',
                            FLEET: r.FLEET || '',
                            TEXT: r.TEXT || '',
                            SURE_PN: r.SURE_PN || ''
                        }));
                    }"""
                )
            except Exception:  # noqa: BLE001
                rows = []
            last_rows = rows or []
            for idx, row in enumerate(last_rows):
                compact = re.sub(r"\s+", "", str(row)).upper()
                if code.upper() in compact and "A320" in compact:
                    frame.evaluate(
                        """(idx) => {
                            const $ = window.jQuery;
                            const grid = $('#I_MATER_NO_FLEET').combogrid('grid');
                            grid.datagrid('selectRow', idx);
                        }""",
                        idx,
                    )
                    selected = True
                    break
        if selected:
            break

    if not selected:
        preview = str(last_rows[:5])[:500]
        raise RuntimeError(f"未找到材料号 {code} 的 A320 combogrid 匹配结果；候选：{preview}")

    # onSelect 后 EasyUI 自动回填显示/隐藏值为 “03ABA1(A320)”；等待该状态，避免查询校验为空。
    try:
        frame.wait_for_function(
            """() => {
                const h = document.querySelector("input.textbox-value[name='I_MATER_NO_FLEET']");
                return !!h && /A320/i.test(h.value || '');
            }""",
            timeout=8000,
        )
    except Exception:  # noqa: BLE001
        frame.wait_for_timeout(900)

    query_btn = frame.locator("a#seach.searchBtn").first
    try:
        with page.expect_response(lambda r: "MM_PARTNUMBERCHAXUN_LIST" in r.url, timeout=20000):
            query_btn.click(timeout=5000)
    except Exception:  # noqa: BLE001 - 响应等待仅为增强稳定性，仍保留固定等待与截图
        frame.wait_for_timeout(5000)

    frame.wait_for_timeout(3500)
    try:
        frame.wait_for_load_state("networkidle", timeout=8000)
    except Exception:  # noqa: BLE001, S110 - networkidle 仅为等待优化，超时不阻断截图
        pass

    body_text = ""
    try:
        body_text = frame.locator("body").inner_text(timeout=1000)
    except Exception:  # noqa: BLE001, S110
        pass
    if "请输入件号或材料号" in body_text:
        raise RuntimeError("AMRO combogrid 未提交有效材料号值，请重新选择 A320 下拉行")

    page.screenshot(path=str(out_path), full_page=True)


def export_material_entries(worklist: dict, entries: list[tuple], *,
                            headed: bool = False, force: bool = False) -> list[dict]:
    """用一次性 AMRO 会话查询材料号并截图；不使用持久化 profile。"""
    cookies = _normalize_cookies(worklist.get("amro_cookies") or [])
    if not worklist.get("amro_logged_in") or not cookies:
        return not_logged_results(entries)

    amro_entry = amro_entry_url(worklist.get("amro_base"))
    results: list[dict] = []
    try:
        from browser import launch
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # noqa: BLE001 - 本机环境缺依赖时给出可操作结果
        return [_record(g, e, seq, status="fail", err=f"本机导出环境缺少 Playwright/浏览器：{exc}")
                for g, e, _i, seq in entries]

    with sync_playwright() as pw:
        browser = launch(pw, headed=headed)
        context = browser.new_context(viewport={"width": 1440, "height": 900}, ignore_https_errors=True)
        page = None
        try:
            context.add_cookies(cookies)
            page = context.new_page()
            page.goto(amro_entry, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(3000)
            if _is_login_page(page):
                return not_logged_results(entries)

            for group_dir, entry, _index, seq in entries:
                chapter = str(entry.get("chapter") or "").strip()
                out_path = group_dir / f"材料号_{_safe(chapter)}.png"
                if not force and out_path.exists() and out_path.stat().st_size > 0:
                    results.append(_record(group_dir, entry, seq, status="skip",
                                           file=_rel(group_dir, out_path), size=out_path.stat().st_size))
                    continue
                if out_path.exists():
                    stamp = time.strftime("%H%M%S")
                    out_path = out_path.with_name(f"{out_path.stem}_{stamp}{out_path.suffix}")
                t0 = time.monotonic()
                try:
                    _run_material_query(page, chapter, out_path)
                    if not out_path.exists() or out_path.stat().st_size <= 0:
                        raise RuntimeError("截图未生成")
                    results.append(_record(group_dir, entry, seq, status="ok",
                                           file=_rel(group_dir, out_path), size=out_path.stat().st_size,
                                           ms=int((time.monotonic() - t0) * 1000)))
                except Exception as exc:  # noqa: BLE001 - 单条失败不影响其它材料号
                    err = str(exc)[:200]
                    try:
                        if page is not None:
                            page.screenshot(path=str(group_dir / f"_error_材料号_{_safe(chapter)}.png"),
                                            full_page=True)
                    except Exception:  # noqa: BLE001, S110 - 错误截图失败不影响失败记录
                        pass
                    results.append(_record(group_dir, entry, seq, status="fail", err=err,
                                           ms=int((time.monotonic() - t0) * 1000)))
        finally:
            try:
                context.close()
            finally:
                browser.close()
    return results

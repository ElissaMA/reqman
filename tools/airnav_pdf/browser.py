"""AirNavX 页面交互：登录、适用性切换、按章节号检索、原生打印、附件下载。

页内 JS 与选择器移植自 airnav_research（AirNavX V2.10.2 实测）：
  tools/airnav_fetch.py  auto_login / select_aircraft
2026-12 改造：导出改用浏览器原生打印通道（popup.pdf），
因此移除了早期的 window.open 打桩捕获、HTML 图片内联、离线 PDF 渲染三套逻辑。
AirNavX 升级会导致选择器失效，此时需同步更新本文件内嵌 JS。
"""
from __future__ import annotations

import re
import time

# ---------- 页内 JS（与 airnav_research 保持一致，勿随意重写） ----------

def launch(pw, headed: bool = False):
    """启动浏览器：优先系统 Edge/Chrome 通道，回退 chromium。"""
    last_error = None
    for kwargs in ({"channel": "msedge"}, {"channel": "chrome"}, {}):
        try:
            return pw.chromium.launch(headless=not headed, **kwargs)
        except Exception as exc:  # noqa: BLE001 - 通道不可用时依次回退
            last_error = exc
    raise SystemExit(f"未找到可用浏览器（需 Edge / Chrome / chromium）：{last_error}")


def auto_login(page, base_url: str, code: str, timeout_polls: int = 10):
    """无头自动填码登录；已有会话直接返回。失败即退出（不重试，防锁定）。"""
    page.goto(base_url, wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)
    # 已有会话时页面直接可用；不固定 sleep，最多等 3s 看登录框是否出现。
    try:
        page.wait_for_selector("#accessModal", state="attached", timeout=3000)
    except Exception:  # noqa: BLE001 - 没出现即视为已登录
        return
    if not page.evaluate("() => !!document.querySelector('#accessModal')"):
        return
    page.fill('input[name="access-code"]', code)
    page.click('#accessModal input[type="submit"]')
    err = ""
    for _ in range(timeout_polls):
        page.wait_for_timeout(1500)
        if not page.evaluate("() => !!document.querySelector('#accessModal')"):
            return
        err = page.evaluate(
            "() => (document.querySelector('#access-code-error')?.innerText || '').trim()")
    raise SystemExit(f"自动登录失败（{err or '未知原因'}）。若 Access code 已变更，请删除 .access_code 后重试。")


def wait_task_ready(page, timeout_ms: int = 30000) -> bool:
    """条件等待：正文 + Print 按钮同时就绪（替代固定睡眠）。"""
    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        state = page.evaluate(READY_JS)
        if state["modal"]:
            # 必须用普通异常：SystemExit 不是 Exception 子类，会绕过
            # _export_one / _worker / export_category / main 的全部兜底，
            # 导致该线程剩余任务从 manifest 里静默消失。
            raise RuntimeError("登录态丢失（Access code 弹窗出现），请重新运行")
        if state["task"] and state["btn"]:
            return True
        page.wait_for_timeout(500)
    return False


def read_header(page) -> tuple[str, str, str] | None:
    """读取页眉 `MSN: xxxxx - 机号 - FSN: xxx`，三项用于校验适用性生效。"""
    text = page.evaluate("() => (document.body.innerText || '').replace(/\\s+/g, ' ')")
    match = re.search(r"MSN:\s*([0-9A-Z]+)\s*-\s*([A-Z0-9-]+)\s*-\s*FSN:\s*([0-9A-Z]+)", text)
    return match.groups() if match else None


def select_aircraft(page, msn: str, reg: str, fsn: str, attempts: int = 16) -> tuple[str, str, str]:
    """按 MSN+机号+FSN 精确选中飞机，并轮询确认页眉三项生效。

    参考手册地址通常自带 `tailNumber`，页面已按该机渲染、页眉也显示目标机号。
    此时**不要**再操作下拉：在 IPC 等页面上点开适用性控件会破坏页面状态
    （实测选机后页眉读不到机号，随后 Print 捕获为空）。
    仅当页眉与目标不一致时才走下拉流程。

    选项格式实测为 `06369 B-1882 - 452`；必须精确三段匹配，不能只 includes 机号
    （否则 B-1882 与 B-18820 之类会误选）。
    """
    target = (msn, reg, fsn)
    header = read_header(page)
    if header == target:
        return header          # 地址已带正确适用性，无需重新选择

    expected = f"{msn} {reg} - {fsn}"
    # 搜索页的选机下拉平均要 10s 才渲染出来，必须用定位器轮询等待，
    # 不能靠调用方固定 sleep —— 实测固定等 2.5s 后 click 会空等满 30s 超时。
    listbox = page.get_by_role("listbox", name="MSN - TN - FSN").first
    listbox.wait_for(state="visible", timeout=30000)
    listbox.click()
    page.wait_for_timeout(600)      # 展开动画/选项渲染
    page.get_by_role("searchbox", name="Start typing to filter the list...").fill(reg)

    picked = None
    for _ in range(attempts):
        page.wait_for_timeout(150)
        picked = page.evaluate(
            """(expected) => {
              for (const opt of document.querySelectorAll('[role="option"], li[role="option"], .option, md-option')) {
                const text = (opt.innerText || '').replace(/\\s+/g, ' ').trim();
                if (text.includes(expected)) return text;
              }
              return null;
            }""", expected)
        if picked:
            break
    if not picked:
        raise SystemExit(f"下拉中未找到飞机「{expected}」，请确认飞机库 MSN/FSN 与 AirNavX 一致")

    page.evaluate(
        """(expected) => {
          for (const opt of document.querySelectorAll('[role="option"], li[role="option"], .option, md-option')) {
            const text = (opt.innerText || '').replace(/\\s+/g, ' ').trim();
            if (text.includes(expected)) {
              (opt.querySelector('input[type="checkbox"], .md-container') || opt).click();
              return true;
            }
          }
          return false;
        }""", expected)
    page.keyboard.press("Escape")

    # 校验适用性生效：文档页看页眉；搜索页无页眉，改看 URL 的 tailNumber
    for _ in range(attempts):
        page.wait_for_timeout(150)
        header = read_header(page)
        if header:
            if header != (msn, reg, fsn):
                raise SystemExit(f"适用性校验失败：页眉 {header} 与目标 {(msn, reg, fsn)} 不一致")
            return header
        if "tailNumber" in page.url:
            return (msn, reg, fsn)
    raise SystemExit("适用性选择后未确认生效（页眉无机号且 URL 无 tailNumber）")


DISMISS_JS = """() => {
  document.querySelectorAll('.modal-backdrop').forEach(e => e.remove());
  document.querySelectorAll('.modal.show, [role="dialog"]').forEach(e => {
    const b = e.querySelector('[data-dismiss="modal"], .close, button.close');
    if (b) b.click();
  });
}"""

READY_JS = """() => {
  const text = document.body.innerText || '';
  // 正文就绪判据：AMM 任务页含 "TASK 21-52-23-…"，但 SHEET/IPC 是插图页
  // （编号形如 21-52-41-27J、Figure … (SHEET 1/3)），不含该格式。
  // 故放宽为：正文足够 + 出现 AirNavX 正文标志之一。
  const hasBody = text.length > 500;
  const hasContent = /TASK \\d{2}-/.test(text) ||
                     /Figure\\s+\\d{2}-\\d{2}-/i.test(text) ||
                     /\\b(CHAPTER|SUBJECT|REFERENCES)\\b/i.test(text);
  // Print 按钮常驻 DOM，但不可用时会带 ng-hide；必须排除，否则误判可导出
  const printable = [...document.querySelectorAll('button[aria-label="Print"], button')].some((b) => {
    const isPrint = b.getAttribute('aria-label') === 'Print' ||
      (b.querySelector('.material-icons')?.textContent) === 'print';
    if (!isPrint) return false;
    if (String(b.className || '').includes('ng-hide')) return false;
    const s = getComputedStyle(b);
    return s.display !== 'none' && s.visibility !== 'hidden' && b.offsetParent !== null;
  });
  return {
    btn: printable,
    modal: !!document.querySelector('#accessModal'),
    task: hasBody && hasContent,
  };
}"""

# ==================== 章节号检索与导出（2026-12 改造）====================
# 由「直接打开已存 URL」改为「按章节号搜索定位」，并自动带出该手册的 EB/MT 附件。
# 实测依据：
#   - 完整章节号搜索首条即目标文档（12 样本命中 11，唯一例外是 "FIG ." 含空格）。
#   - 截断章节号会命中 AWM/TEM，必须用完整号。
#   - 附件在手册页的 Angular scope vm.alContent 中，含 trId 与 trLabel。

# 页面导航超时：Playwright 默认 30s，AirNavX 慢时易误判
NAV_TIMEOUT_MS = 60000
SEARCH_URL_PATH = "/search/text"
SEARCH_BOX_NAME = "Search on your content"
RESULT_CARD = 'div.md-card[role="button"]'

# 读附件清单：优先 Angular scope，失败时回退扫描 DOM
READ_ATTACHMENTS_JS = """() => {
  // 1) Angular scope（首选，含 trId/trLabel 完整信息）
  for (const n of document.querySelectorAll('[ng-repeat*="al in vm.alContent"]')) {
    const s = window.angular && window.angular.element(n).scope();
    if (s && s.vm && Array.isArray(s.vm.alContent)) {
      return s.vm.alContent.map((a) => ({
        trId: a.trId || '', trLabel: a.trLabel || '',
        al: !!a.al, trAuto: !!a.trAuto,
      })).filter((a) => a.trId);
    }
  }
  // 2) 向上找含 alContent 的 scope
  for (const btn of document.querySelectorAll('button[aria-label="Attachments"]')) {
    let el = btn;
    for (let d = 0; d < 8 && el; d++, el = el.parentElement) {
      const s = window.angular && window.angular.element(el).scope();
      if (s && s.vm && Array.isArray(s.vm.alContent)) {
        return s.vm.alContent.map((a) => ({
          trId: a.trId || '', trLabel: a.trLabel || '',
          al: !!a.al, trAuto: !!a.trAuto,
        })).filter((a) => a.trId);
      }
    }
  }
  // 3) DOM 兜底：只有标签，无 trId（调用方据此判定不可用）
  return [...document.querySelectorAll('.attachment-field')]
    .map((e) => ({trId: '', trLabel: (e.innerText || '').trim(), al: true, trAuto: false}))
    .filter((a) => a.trLabel);
}"""

# 当前页面是否为纯 PDF 附件视图（embed 内嵌）
EMBED_PDF_JS = """() => {
  const e = document.querySelector('embed[type="application/pdf"], object[type="application/pdf"]');
  return e ? (e.src || e.data || null) : null;
}"""

# 结果校验用的类型标识（与 src/reqman/services/manual_chapter.py 保持一致）
_TYPE_MARKER = {"AMM": "AMM", "IPC": "IPC-"}


def search_page_url(base_url: str, wc: str = "") -> str:
    """搜索页地址。**必须带 wc**（其中含 tailNumber），否则飞机适用性会丢失。

    实测：不带参数打开 /search/text 会让选机结果失效，导出的 PDF 里
    「TAIL NUMBER - MSN - FSN」为空——这正是用户报的"未选定飞机号"。
    """
    base = f"{base_url.rstrip('/')}{SEARCH_URL_PATH}"
    return f"{base}?wc={wc}" if wc else base


def current_wc(page) -> str:
    """从当前 URL 提取 wc（含 tailNumber），供后续导航保持适用性。"""
    from urllib.parse import parse_qs, urlsplit

    return (parse_qs(urlsplit(page.url).query).get("wc") or [""])[0]


class SearchStageError(RuntimeError):
    """搜索/打开文档的某一阶段失败。

    stage 供上层判断「该原地重搜还是该整页重载」，也用于把阶段写进错误信息
    （此前所有失败都只报「搜索无结果」，无法区分是搜索框没出现、结果没渲染，
    还是文档没就绪，排查成本很高）。
    """

    def __init__(self, stage: str, message: str):
        super().__init__(f"{stage}：{message}")
        self.stage = stage


def search_document(page, base_url: str, keyword: str, manual_type: str,
                    chapter: str, wc: str = "", timeout_ms: int = 15000,
                    reload: bool = True, engine: str = "") -> str:
    """按章节号搜索并打开目标文档，返回文档 itemId（供附件地址使用）。

    分三阶段，各自抛 SearchStageError（带阶段名）：
        搜索页加载 / 搜索框未出现 / 搜索无结果 / 文档未就绪

    超时 30s -> 15s：实测正常搜索 1-2s，卡住时快速失败并重试，比干等 30s
    更快恢复（并发下页面会间歇性卡顿，干等只会把单份耗时拖到 60s）。

    reload=False 时沿用当前页面（不重新 goto）：失败在「结果没渲染」时用它
    原地重搜，省掉整页重载与 SPA 重新引导。
    """
    if reload:
        try:
            page.goto(search_page_url(base_url, wc),
                      wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)
        except Exception as exc:
            raise SearchStageError("搜索页加载失败", str(exc)[:120]) from exc

    box = page.get_by_role("textbox", name=SEARCH_BOX_NAME).first
    try:
        box.wait_for(state="visible", timeout=timeout_ms)
    except Exception as exc:
        raise SearchStageError("搜索框未出现", "搜索页未就绪") from exc
    box.click()
    box.fill(keyword)
    page.get_by_role("button", name="Search", exact=True).first.click()

    cards = page.locator(RESULT_CARD)
    try:
        cards.first.wait_for(state="visible", timeout=timeout_ms)
    except Exception as exc:
        raise SearchStageError("搜索无结果", keyword) from exc

    # 选目标卡片：AMM/IPC 按类型与发动机口径选卡并强校验；件号跳过滤 PNR，取首个 IPC-MF/IF。
    target = None
    if manual_type == "PNR":
        target = _pick_pnr_target(cards, chapter)
    else:
        from manual_chapter import choose_ipc_card_index, is_pw_engine

        total = cards.count()
        card_texts = [(cards.nth(i).inner_text() or "").replace("\n", " ") for i in range(total)]
        if manual_type == "IPC":
            target_index = choose_ipc_card_index(card_texts, chapter, engine)
        else:
            target_index = 0
        target_index = max(0, min(target_index, total - 1)) if total else 0
        target = cards.nth(target_index)
        selected_text = card_texts[target_index] if card_texts else ""
        upper = selected_text.upper()
        marker = _TYPE_MARKER.get(manual_type, "")
        accepted_markers = [marker] if marker else []
        # PW 发动机的 IPC 在 AirNavX 中为 PIPC：结果卡可能以 PIPC 标识开头
        if manual_type == "IPC" and is_pw_engine(engine):
            accepted_markers.append("PIPC")
        want = chapter.replace(" ", "").upper()
        marker_ok = (not accepted_markers) or any(m in upper for m in accepted_markers)
        if not marker_ok or want not in upper.replace(" ", ""):
            raise SearchStageError(
                "首条结果不匹配", f"{chapter} -> {selected_text[:80]}")

    # 点卡片打开文档（同页，保持 wc/tailNumber），不再自行拼 document URL。
    # 卡片 id 即文档 itemId，返回给调用方拼附件地址。
    doc_item = (target.get_attribute("id") or "").strip()
    if not doc_item:
        raise SearchStageError("结果卡片缺少文档标识", chapter)
    target.click()
    # 同页点击是 Angular 内部切换：实测 URL 与标题都不变（仍是 Search : ...），
    # 唯一可靠的判据是 READY_JS 的「正文 + Print 按钮」同时就绪（约 0.4s）。
    # 曾误用「标题变化」判断，导致每份手册空等满 20s 超时。
    if not wait_task_ready(page, timeout_ms):
        raise SearchStageError("文档页未就绪", chapter)
    return doc_item


def _pick_pnr_target(cards, part_number: str):
    """件号搜索：跳过 PNR/SM 结果，返回首个 IPC-MF / IPC-IF 卡片。

    实测同一件号返回 20 条，其中 PNR 占 3-10 条且排在最前；
    IPC-MF/IF 稳定有 10+ 条。用户要求导出 IPC 页面而非 PNR 页。
    """
    total = cards.count()
    for index in range(total):
        text = cards.nth(index).inner_text() or ""
        if "IPC-MF" in text or "IPC-IF" in text:
            return cards.nth(index)
    raise RuntimeError(
        f"件号仅返回 PNR 结果，未找到 IPC-MF/IF 页面：{part_number}"
        f"（共 {total} 条结果）"
    )


def print_document_pdf(page, pdf_path, timeout_ms: int = 30000) -> None:
    """点 Print → 免责声明 PRINT → 接住 popup → popup.pdf()。

    改用浏览器原生打印通道：资源由浏览器自己加载，无需把图片内联成 data URI，
    由此根治早期「PDF 缺图」问题，并可省去整段内联代码。
    """
    page.evaluate(DISMISS_JS)
    print_btn = page.get_by_role("button", name="Print", exact=True).first
    print_btn.wait_for(state="visible", timeout=timeout_ms)
    print_btn.click()

    dlg_btn = page.get_by_role("button", name="PRINT", exact=True).first
    dlg_btn.wait_for(state="visible", timeout=timeout_ms)
    with page.expect_popup(timeout=timeout_ms) as popup_info:
        dlg_btn.click()
    popup = popup_info.value
    popup.wait_for_load_state("networkidle", timeout=timeout_ms)
    # 等图片加载完再出 PDF，避免插图空白
    popup.evaluate(
        """(t) => Promise.race([
            Promise.all([...document.images].map(
                (i) => i.complete ? 0 : new Promise((r) => { i.onload = i.onerror = r; }))),
            new Promise((r) => setTimeout(r, t))])""", 8000)
    popup.pdf(path=str(pdf_path), format="A4", print_background=True, prefer_css_page_size=True)
    popup.close()


def export_pnr_interchange(page, base_url: str, part_number: str, wc: str,
                           pdf_path, timeout_ms: int = 30000) -> str:
    """件号互换性导出：搜索 → 点 PNR 卡片（首位）→ 打印右侧互换性面板。

    与 print_document_pdf 的差异（2026-12 实测 245512-5）：
    - 点击 PNR 卡片后页面**停留搜索页**，不切文档视图（READY.task 一直 False）
    - 右侧面板上的 Print 按钮直接可用，且**没有 PRINT 二次确认框**
    - popup 为 about:blank，内容已注入，无 Airbus 页眉（互换性页本就没有页眉）
    - 因此不能用 wait_task_ready 判定就绪，改为等面板出现 Part Number 表头

    返回 PNR 卡片的 itemId（供日志/排查）。
    """
    page.goto(search_page_url(base_url, wc),
              wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)
    box = page.get_by_role("textbox", name=SEARCH_BOX_NAME).first
    box.wait_for(state="visible", timeout=timeout_ms)
    box.click()
    box.fill(part_number)
    page.get_by_role("button", name="Search", exact=True).first.click()

    cards = page.locator(RESULT_CARD)
    try:
        cards.first.wait_for(state="visible", timeout=timeout_ms)
    except Exception as exc:
        raise RuntimeError(
            f"搜索无结果（该件号在 AirNavX 中未收录）：{part_number}") from exc

    # 取首个 PNR 卡片（实测互换性卡片总是排在首位，其后才是 IPC-MF/IF）
    pnr_card = None
    for index in range(cards.count()):
        text = cards.nth(index).inner_text() or ""
        if "PNR" in text.upper():
            pnr_card = cards.nth(index)
            break
    if pnr_card is None:
        raise RuntimeError(
            f"该件号无互换性数据（未找到 PNR 卡片）：{part_number}")

    doc_item = (pnr_card.get_attribute("id") or "").strip()
    pnr_card.click()

    # 等右侧面板渲染出互换性表头（不能用 wait_task_ready，那是文档页的判据）
    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        has_panel = page.evaluate(
            """() => /Part Number/i.test(document.body.innerText || '')""")
        if has_panel:
            break
        page.wait_for_timeout(300)
    else:
        raise RuntimeError(f"互换性面板未渲染：{part_number}")

    page.evaluate(DISMISS_JS)
    print_btn = page.get_by_role("button", name="Print", exact=True).first
    print_btn.wait_for(state="visible", timeout=timeout_ms)
    # 互换性页面点击 Print 直接开 popup，没有 PRINT 确认框
    with page.expect_popup(timeout=timeout_ms) as popup_info:
        print_btn.click()
    popup = popup_info.value
    # popup 为 about:blank 且内容已注入；不等 networkidle（会一直不触发），
    # 改为等正文出现互换性表头再出 PDF。
    wait_ready = time.monotonic() + timeout_ms / 1000
    last_error: Exception | None = None
    while time.monotonic() < wait_ready:
        try:
            if popup.evaluate(
                    "() => /Part Number/i.test(document.body.innerText || '')"):
                break
        except Exception as exc:  # noqa: BLE001 - 首页面尚未就绪，继续轮询
            last_error = exc
        popup.wait_for_timeout(200)
    if last_error is not None and not popup.evaluate(
            "() => (document.body.innerText || '').length > 0"):
        raise RuntimeError(f"互换性 popup 未渲染：{part_number}（{last_error}）")
    popup.pdf(path=str(pdf_path), format="A4", print_background=True,
              prefer_css_page_size=True)
    popup.close()
    return doc_item


def read_attachments(page) -> list[dict]:
    """读取当前手册页的附件清单（EB/MT）。无附件返回空列表。"""
    try:
        items = page.evaluate(READ_ATTACHMENTS_JS) or []
    except Exception:  # noqa: BLE001 - 页面切换中可能取不到
        return []
    # 只保留可用的（有 trId），DOM 兜底项无 trId 无法下载
    return [it for it in items if it.get("trId")]


def revision_of(doc_item: str) -> str:
    """从文档 itemId 提取 revisionItemId（如 802491_SGML_C）。

    itemId 形如 `802491_SGML_C_EN71130001001000`，revisionItemId 是
    「SVGML 段及其后一段」为止的前缀。此前用
    `doc_item if "_SGML" in doc_item else ...` 判断写反了，导致把整个
    itemId 当作 revision 传给服务端（实测 AirNavX 宽容才没暴露）。
    """
    parts = doc_item.split("_")
    for i, part in enumerate(parts):
        if part.upper() == "SGML":
            return "_".join(parts[: i + 2])       # 802491 + SGML + C
    return parts[0]                                # 兜底：仅文档集编号


def build_attachment_url(base_url: str, doc_item: str, wc: str, tr_id: str) -> str:
    """由手册 itemId、wc 与附件 trId 拼出附件地址（itemType=TRSOL）。

    实测：maximize?itemFormat=BINARY&revisionItemId={revisionItemId}
          &itemId={trId}&itemType=TRSOL&wc={手册wc}&context=document&viewMinimize=false

    显式传参而非从 page.url 解析：改用同页点击后，URL 停留在 /search/text，
    里面没有文档 itemId。
    """
    revision = revision_of(doc_item)
    return (f"{base_url.rstrip('/')}/maximize?itemFormat=BINARY"
            f"&revisionItemId={revision}&itemId={tr_id}&itemType=TRSOL"
            f"&wc={wc}&context=document&viewMinimize=false")


def download_attachment(page, base_url: str, doc_item: str, wc: str,
                        tr_id: str, dest_path) -> int:
    """下载单个附件 PDF，返回字节数。

    附件页是内嵌 PDF（embed），在页面上下文 fetch 可自动带会话 Cookie，
    拿到的是出版商原始 PDF，无需打印或渲染。
    """
    url = build_attachment_url(base_url, doc_item, wc, tr_id)
    page.goto(url, wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)
    # embed 由 Angular 异步渲染，轮询等待而非固定睡眠（实测个别附件需要更久）
    embed_src = None
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        try:
            embed_src = page.evaluate(EMBED_PDF_JS)
        except Exception:  # noqa: BLE001 - 页面跳转瞬间取不到
            embed_src = None
        if embed_src:
            break
        page.wait_for_timeout(500)
    if not embed_src:
        raise RuntimeError("附件页未找到内嵌 PDF（等待 20s 仍未渲染）")
    data = page.evaluate(
        """async (u) => {
            const resp = await fetch(u, {credentials: 'include'});
            if (!resp.ok) throw new Error('HTTP ' + resp.status);
            const buf = new Uint8Array(await resp.arrayBuffer());
            let binary = '';
            for (let i = 0; i < buf.length; i += 8192) {
                binary += String.fromCharCode.apply(null, buf.subarray(i, i + 8192));
            }
            return btoa(binary);
        }""", embed_src)
    import base64
    raw = base64.b64decode(data)
    if not raw.startswith(b"%PDF"):
        raise RuntimeError("附件内容不是 PDF")
    dest_path.write_bytes(raw)
    return len(raw)

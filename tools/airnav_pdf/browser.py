"""AirNavX 页面交互：登录、适用性切换、Print HTML 捕获、PDF 渲染。

页内 JS 与选择器移植自 airnav_research（AirNavX V2.10.2 实测）：
  tools/airnav_fetch.py  auto_login / select_aircraft / print_capture
  tools/amm_render.py    find_edge / inject_page_rule / render / count_pages
移植点：Edge 通道换成 chromium（Linux 无 Edge 时自动回退），去除 Windows 绝对路径。
AirNavX 升级会导致选择器失效，此时需同步更新本文件内嵌 JS。
"""
from __future__ import annotations

import re
import shutil
import subprocess
import time

# ---------- 页内 JS（与 airnav_research 保持一致，勿随意重写） ----------

DISMISS_JS = """() => {
  document.querySelectorAll('.modal-backdrop').forEach(e => e.remove());
  document.querySelectorAll('.modal.show, [role="dialog"]').forEach(e => {
    const b = e.querySelector('[data-dismiss="modal"], .close, button.close');
    if (b) b.click();
  });
}"""

INSTALL_CAPTURE_JS = """() => {
  if (window.__zcCapture) { window.__zcCapture.chunks = []; window.__zcCapture.urls = []; return 'reused'; }
  const state = { chunks: [], urls: [], originalOpen: window.open };
  window.__zcCapture = state;
  window.open = function (url, name, features) {
    state.urls.push(String(url));
    const holder = { buffer: '' };
    const stub = {
      document: {
        open() { holder.buffer = ''; return this; },
        write(c) { holder.buffer += String(c); },
        writeln(c) { holder.buffer += String(c) + '\\\\n'; },
        close() { state.chunks.push(holder.buffer); },
        get body() { return { innerHTML: holder.buffer, appendChild() {}, style: {} }; },
        get documentElement() { return { innerHTML: holder.buffer }; },
        createElement() { return { style: {}, setAttribute() {}, appendChild() {}, classList: { add() {} } }; },
        head: { appendChild() {} },
        getElementById() { return null; }, querySelector() { return null; },
        querySelectorAll() { return []; }, addEventListener() {},
      },
      focus() {}, print() {}, blur() {}, moveTo() {}, resizeTo() {},
      close() { state.chunks.push(holder.buffer); },
      location: { href: 'about:blank', replace() {}, assign() {} },
      addEventListener() {},
    };
    return stub;
  };
  return 'installed';
}"""

RESTORE_CAPTURE_JS = """() => {
  if (window.__zcCapture && window.__zcCapture.originalOpen) window.open = window.__zcCapture.originalOpen;
  return 'restored';
}"""

CLICK_PRINT_JS = """() => {
  const visible = (b) => {
    const s = getComputedStyle(b);
    if (s.display === 'none' || s.visibility === 'hidden') return false;
    // AirNavX 用 Angular 的 ng-hide 类隐藏不可用按钮：IPC 插图页的 Print
    // 按钮常驻 DOM 但带 ng-hide，点击无效，必须排除
    return !String(b.className || '').includes('ng-hide') && b.offsetParent !== null;
  };
  let btn = [...document.querySelectorAll('button[aria-label="Print"]')].find(visible);
  if (!btn) btn = [...document.querySelectorAll('button')].find((b) =>
    (b.querySelector('.material-icons')?.textContent) === 'print' && visible(b));
  if (!btn) return false;
  btn.click();
  return true;
}"""

# 判定页面是否提供打印能力：IPC/SHEET 等插图页可能只读，无 Print 入口
HAS_PRINT_JS = """() => {
  const picks = [...document.querySelectorAll('button[aria-label="Print"], button')];
  return picks.some((b) => {
    const hides = String(b.className || '').includes('ng-hide');
    const s = getComputedStyle(b);
    const shown = s.display !== 'none' && s.visibility !== 'hidden' && b.offsetParent !== null;
    const isPrint = b.getAttribute('aria-label') === 'Print' ||
      (b.querySelector('.material-icons')?.textContent) === 'print';
    return isPrint && shown && !hides;
  });
}"""

HAS_DISCLAIMER_JS = """() => !!document.querySelector('md-dialog.disclaimer-print-dialog button')"""

CLICK_DISCLAIMER_JS = """() => {
  // 免责声明弹窗只有一个 PRINT 按钮，但对话框内可能还有隐藏/其他按钮：
  // `return false` 必须放在循环外，否则第一个不匹配的按钮就会中断整个查找。
  const buttons = [...document.querySelectorAll('md-dialog.disclaimer-print-dialog button')];
  for (const button of buttons) {
    if ((button.innerText || '').trim().toUpperCase().includes('PRINT')) {
      button.click();
      return true;
    }
  }
  return false;
}"""

READ_CAPTURE_JS = """() => {
  const chunks = (window.__zcCapture?.chunks || []).filter(Boolean);
  chunks.sort((a, b) => b.length - a.length);
  return chunks[0] || '';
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

PAGE_RULE = "<style>@page{size:A4;}</style>"
CHARSET = '<meta charset="utf-8">'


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
    page.goto(base_url)
    page.wait_for_load_state("domcontentloaded")
    page.wait_for_timeout(2000)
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
            raise SystemExit("登录态丢失（Access code 弹窗出现），请重新运行")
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
    page.get_by_role("listbox", name="MSN - TN - FSN").click()
    page.wait_for_timeout(1200)
    page.get_by_role("searchbox", name="Start typing to filter the list...").fill(reg)

    picked = None
    for _ in range(attempts):
        page.wait_for_timeout(250)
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

    for _ in range(attempts):
        page.wait_for_timeout(250)
        header = read_header(page)
        if header:
            if header != (msn, reg, fsn):
                raise SystemExit(f"适用性校验失败：页眉 {header} 与目标 {(msn, reg, fsn)} 不一致")
            return header
    raise SystemExit("适用性选择后页眉未显示机号，无法确认导出对象")


def print_capture(page, attempts: int = 3) -> str:
    """Print 捕获：安装钩子 → 点击 → 轮询免责声明 → 轮询捕获结果。失败重载重试一次。"""
    for attempt in range(attempts):
        page.evaluate(DISMISS_JS)
        page.evaluate(INSTALL_CAPTURE_JS)
        # 按钮可能在正文就绪后才由 Angular 渲染出来，轮询等待而非一次性判定
        clicked_ok = False
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if page.evaluate(CLICK_PRINT_JS):
                clicked_ok = True
                break
            page.wait_for_timeout(500)
        if not clicked_ok:
            page.evaluate(RESTORE_CAPTURE_JS)
            if attempt == 0:
                page.reload()
                page.wait_for_load_state("domcontentloaded")
                wait_task_ready(page)
                continue
            raise RuntimeError("PRINT_BUTTON_NOT_FOUND")
        # 单循环同时处理「免责声明点击」与「捕获结果轮询」：
        # 拆成两个串行循环时，点击后到开始轮询之间存在时序间隙，
        # 实测会导致同名页面约 50% 概率捕获为空（PRINT_HTML_EMPTY）。
        deadline = time.monotonic() + 20
        raw = ""
        disclaimer_clicked = False
        while time.monotonic() < deadline:
            page.wait_for_timeout(300)
            if not disclaimer_clicked and page.evaluate(HAS_DISCLAIMER_JS):
                disclaimer_clicked = bool(page.evaluate(CLICK_DISCLAIMER_JS))
            raw = page.evaluate(READ_CAPTURE_JS)
            if raw:
                break
        page.evaluate(RESTORE_CAPTURE_JS)
        page.evaluate(DISMISS_JS)
        if raw:
            return raw
        if attempt < attempts - 1:
            page.reload()
            page.wait_for_load_state("domcontentloaded")
            if not wait_task_ready(page):
                continue
            page.wait_for_timeout(1500)   # 给 Angular 渲染留出时间
    raise RuntimeError("PRINT_HTML_EMPTY")


def inject_page_rule(html: str) -> str:
    """补 charset 与 A4 页面规则；打印包装层无 charset，Edge 会按 GBK 误解码。"""
    page_rule = "" if "@page{size:A4" in html or "@page {size:A4" in html else PAGE_RULE
    if CHARSET not in html[:400]:
        index = html.find("<head>")
        if index == -1:
            return CHARSET + page_rule + html
        cut = index + len("<head>")
        return html[:cut] + CHARSET + page_rule + html[cut:]
    if page_rule:
        index = html.find("</head>")
        if index == -1:
            return page_rule + html
        return html[:index] + page_rule + html[index:]
    return html


def find_browser_binary() -> str:
    """headless 打印二进制：优先 Edge（Windows），回退 chrome/chromium。"""
    from pathlib import Path

    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for candidate in candidates:
        if Path(candidate).is_file():
            return candidate
    for name in ("msedge", "google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    raise SystemExit("未找到可用于打印 PDF 的浏览器（需 Edge / Chrome / chromium）")


def render_pdf(html: str, pdf_path, scratch_dir) -> int:
    """HTML → PDF（无头浏览器 --print-to-pdf），返回字节数。"""
    from pathlib import Path

    binary = find_browser_binary()
    pdf_path = Path(pdf_path)
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    source = Path(scratch_dir) / "prepared.html"
    source.write_text(inject_page_rule(html), encoding="utf-8")
    command = [
        binary, "--headless", "--disable-gpu", "--no-pdf-header-footer",
        "--run-all-compositor-stages-before-draw", "--virtual-time-budget=10000",
        f"--print-to-pdf={pdf_path}", source.as_uri(),
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=180,
                            encoding="utf-8", errors="replace", check=False)
    if not pdf_path.is_file() or pdf_path.stat().st_size == 0:
        raise RuntimeError(f"RENDER_FAILED rc={result.returncode} {(result.stderr or '')[-300:]}")
    return pdf_path.stat().st_size

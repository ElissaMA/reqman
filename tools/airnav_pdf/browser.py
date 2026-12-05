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

# ---------- 资源内联（移植自 airnav_research/tools/airnav_fetch.py）----------
# 打印捕获得到的是自包含 HTML，但其中 <img>/CSS/字体仍是**相对路径**；
# 用 file:// 渲染 PDF 时这些路径指向不存在的本地文件，图片全部丢失。
# 必须先把所有外部资源转成 data URI，PDF 才会与原网页一致。

COLLECT_RUNTIME_IMAGES_JS = """() => {
  const map = {};
  for (const image of [...document.querySelectorAll('img')]) {
    const src = image.getAttribute('src') || '';
    if (!src || src.indexOf('data:') === 0) continue;
    const cls = String(image.className || '').trim();
    if (cls && !map[cls]) map[cls] = src;
  }
  return map;
}"""

INLINE_JS = """async (args) => {
  const [overrideBase, runtimeImages] = args;
  const rawHtml = String(window.__zcRaw || '');
  const sniffMime = (bytes) => {
    const b = bytes;
    if (b.length > 8 && b[0] === 0x89 && b[1] === 0x50) return 'image/png';
    if (b.length > 3 && b[0] === 0xff && b[1] === 0xd8) return 'image/jpeg';
    if (b.length > 3 && b[0] === 0x47 && b[1] === 0x49) return 'image/gif';
    if (b.length > 3 && b[0] === 0x42 && b[1] === 0x4d) return 'image/bmp';
    if (b.length > 3 && b[0] === 0x00 && b[1] === 0x01) return 'font/ttf';
    if (b.length > 3 && b[0] === 0x4f && b[1] === 0x54) return 'font/otf';
    if (b.length > 3 && b[0] === 0x77 && b[1] === 0x4f) return 'font/woff';
    if (b.length > 3 && b[0] === 0x77 && b[1] === 0x32) return 'font/woff2';
    let head = '';
    try { head = new TextDecoder('utf-8', { fatal: false }).decode(b.slice(0, 2048)).toLowerCase(); } catch (e) { head = ''; }
    if (head.indexOf('<svg') !== -1) return 'image/svg+xml';
    if (head.indexOf('<!doctype html') !== -1 || head.indexOf('<html') !== -1) return 'text/html';
    if (head.indexOf('{') !== -1 && head.indexOf('}') !== -1) return 'text/css';
    return 'application/octet-stream';
  };
  const TRANSPARENT_GIF = 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7';
  const doc = new DOMParser().parseFromString(rawHtml, 'text/html');
  const baseEl = doc.querySelector('base');
  const base = overrideBase || (baseEl ? baseEl.getAttribute('href') : location.href);
  const absolute = (url) => { try { return new URL(url, base).href; } catch (e) { return url; } };
  const isInline = (url) => /^(data:|blob:|about:|javascript:|mailto:|tel:|#)/i.test(url || '');
  const cache = new Map();
  const resources = [];
  const toBase64 = (bytes) => {
    let binary = '';
    for (let i = 0; i < bytes.length; i += 8192) binary += String.fromCharCode.apply(null, bytes.subarray(i, i + 8192));
    return btoa(binary);
  };
  const load = async (url, required, asText, kind) => {
    const key = url + (asText ? '#text' : '');
    if (cache.has(key)) return cache.get(key);
    const role = kind || 'decoration';
    const record = { url, status: 0, required, ok: false, error: '', role };
    let result = null;
    try {
      const response = await fetch(url, { credentials: 'include' });
      record.status = response.status;
      if (!response.ok) throw new Error('HTTP ' + response.status);
      if (asText) { result = await response.text(); }
      else {
        const bytes = new Uint8Array(await response.arrayBuffer());
        result = 'data:' + sniffMime(bytes) + ';base64,' + toBase64(bytes);
      }
      record.ok = true;
    } catch (error) {
      record.error = String(error).slice(0, 120);
      if (role === 'decoration' && (record.status === 404 || record.status === 410)) {
        record.required = false;
        result = asText ? '' : TRANSPARENT_GIF;
      } else { result = null; }
    }
    resources.push(record);
    cache.set(key, result);
    return result;
  };
  const processCss = async (cssText, cssUrl) => {
    const resolveCss = (u) => { try { return new URL(u, cssUrl).href; } catch (e) { return u; } };
    for (const item of [...cssText.matchAll(/@import\\\\s+(?:url\\\\(\\\\s*)?['"]?([^'")\\\\s]+)['"]?\\\\s*\\\\)?\\\\s*;/gi)]) {
      const imported = await load(resolveCss(item[1]), true, true, 'decoration');
      if (imported) cssText = cssText.split(item[0]).join(imported);
    }
    for (const item of [...cssText.matchAll(/url\\\\(\\\\s*(['"]?)([^'")]+)\\\\1\\\\s*\\\\)/gi)]) {
      const raw = item[2].trim();
      if (isInline(raw)) continue;
      const dataUri = await load(resolveCss(raw), true, false, 'decoration');
      if (dataUri) cssText = cssText.split(item[0]).join('url(' + dataUri + ')');
    }
    return cssText;
  };
  for (const link of [...doc.querySelectorAll('link[rel~="stylesheet" i][href]')]) {
    const href = absolute(link.getAttribute('href'));
    if (isInline(href)) continue;
    const cssText = await load(href, true, true, 'decoration');
    const style = doc.createElement('style');
    style.textContent = cssText ? await processCss(cssText, href) : '';
    link.parentNode.replaceChild(style, link);
  }
  for (const style of [...doc.querySelectorAll('style')]) style.textContent = await processCss(style.textContent || '', base);
  for (const node of [...doc.querySelectorAll('[style]')]) {
    const value = node.getAttribute('style') || '';
    if (value.indexOf('url(') === -1) continue;
    node.setAttribute('style', await processCss(value, base));
  }
  const rewriteSrcset = async (value) => {
    const out = [];
    for (const part of value.split(',')) {
      const trimmed = part.trim();
      if (!trimmed) continue;
      const pieces = trimmed.split(/\\\\s+/);
      const raw = pieces.shift();
      if (isInline(raw)) { out.push(trimmed); continue; }
      const dataUri = await load(absolute(raw), true, false, 'content');
      out.push((dataUri || raw) + (pieces.length ? ' ' + pieces.join(' ') : ''));
    }
    return out.join(', ');
  };
  for (const node of [...doc.querySelectorAll('img, source, input[type="image"]')]) {
    const cls = String(node.getAttribute('class') || '').trim();
    let src = node.getAttribute('src');
    if (!src && runtimeImages && cls && runtimeImages[cls]) src = runtimeImages[cls];
    if (src && !isInline(src)) {
      const dataUri = await load(absolute(src), true, false, 'content');
      if (dataUri) node.setAttribute('src', dataUri);
    }
    const srcset = node.getAttribute('srcset');
    if (srcset) node.setAttribute('srcset', await rewriteSrcset(srcset));
  }
  for (const script of [...doc.querySelectorAll('script[src]')]) {
    const src = absolute(script.getAttribute('src'));
    if (isInline(src)) continue;
    const text = await load(src, false, true, 'decoration');
    if (text) {
      const inline = doc.createElement('script');
      inline.textContent = text;
      script.parentNode.replaceChild(inline, script);
    }
  }
  const leftovers = new Set();
  for (const script of [...doc.querySelectorAll('script:not([src])')]) {
    for (const item of [...(script.textContent || '').matchAll(/['"]([^'"]*?(?:\\\\.png|\\\\.jpe?g|\\\\.gif|\\\\.svg|\\\\.css|\\\\.woff2?|\\\\.ttf|\\\\.otf))['"]/gi)]) {
      if (!isInline(item[1])) leftovers.add(item[1]);
    }
  }
  const assetMap = new Map();
  for (const relative of leftovers) {
    const dataUri = await load(absolute(relative), false, false, 'decoration');
    if (dataUri) assetMap.set(relative, dataUri);
  }
  if (assetMap.size) {
    for (const script of [...doc.querySelectorAll('script')]) {
      let text = script.textContent || '';
      let changed = false;
      for (const [relative, dataUri] of assetMap) {
        if (text.indexOf(relative) === -1) continue;
        text = text.split(relative).join(dataUri);
        changed = true;
      }
      if (changed) script.textContent = text;
    }
  }
  return {
    html: '<!DOCTYPE html>' + doc.documentElement.outerHTML,
    failures: resources.filter((r) => !r.ok && r.required).map((r) => r.url),
    stats: {
      ok: resources.filter((r) => r.ok).length,
      failed: resources.filter((r) => !r.ok).length,
      images: doc.querySelectorAll('img[src^="data:"]').length,
    },
  };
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

# 弹窗是否已关闭：点击 PRINT 后弹窗消失即代表打印已触发（比「按钮存在」可靠）
DIALOG_GONE_JS = """() => !document.querySelector('md-dialog.disclaimer-print-dialog button')"""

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
    page.wait_for_timeout(600)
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


def print_capture(page, base_url: str = "", attempts: int = 2,
                  full_msn: tuple[str, str, str] | None = None) -> str:
    """Print 捕获：安装钩子 → 点击 → 轮询免责声明 → 轮询捕获结果。

    实测：首次点 Print 无响应后页面进入坏状态，不 reload 再点也失败；
    reload 后一次即成功（约 0.8s）。故失败立即 reload，并把 full_msn
    传进来以便 reload 后重新选机、保持适用性。
    """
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
        # 单循环同时处理「免责声明点击」与「捕获结果轮询」。
        # 实测：选机后**首次**点 Print 常无反应（弹窗都不出现），第二次 1 秒内即捕获。
        # 因此首次等待窗口设短（4s），无响应就立刻重试，而不是傻等 20s。
        deadline = time.monotonic() + (4 if attempt == 0 else 20)
        raw = ""
        while time.monotonic() < deadline:
            raw = page.evaluate(READ_CAPTURE_JS)
            if raw:
                break
            if page.evaluate(HAS_DISCLAIMER_JS):
                page.evaluate(CLICK_DISCLAIMER_JS)
            page.wait_for_timeout(150)
        page.evaluate(RESTORE_CAPTURE_JS)
        page.evaluate(DISMISS_JS)
        if raw:
            return inline_resources(page, raw, base_url)
        # 实测：首次点 Print 无响应后，页面进入坏状态——不 reload 再点多少次都失败；
        # reload 后一次即成功（0.8s）。故失败立即 reload 重来，别在坏页面上空转。
        if attempt < attempts - 1:
            page.reload()
            page.wait_for_load_state("domcontentloaded")
            if not wait_task_ready(page):
                continue
            page.wait_for_timeout(800)    # 给 Angular 渲染留出时间
            if full_msn:
                select_aircraft(page, *full_msn)
    raise RuntimeError("PRINT_HTML_EMPTY")


def inline_resources(page, raw_html: str, base_url: str = "") -> str:
    """把捕获 HTML 中的外部资源全部转 data URI，返回自包含 HTML。

    不做这一步，PDF 里所有图片/字体/样式都会缺失——捕获到的 src 是相对路径
    （cssXsl/commonResources/images/…），用 file:// 渲染时找不到文件。

    失败不阻断：装饰图降级为透明占位，正文图保留原值，调用方仍可出 PDF。
    """
    page.evaluate("(h) => { window.__zcRaw = h; }", raw_html)
    try:
        runtime_images = page.evaluate(COLLECT_RUNTIME_IMAGES_JS)
    except Exception:  # noqa: BLE001 - 页面已跳走时降级为空映射
        runtime_images = {}
    try:
        result = page.evaluate(INLINE_JS, [base_url, runtime_images or {}])
    except Exception:  # noqa: BLE001 - 内联失败时退回原始 HTML，保证仍能出图外的内容
        return raw_html
    html = (result or {}).get("html") or raw_html
    failures = (result or {}).get("failures") or []
    if failures:
        # 顶层打印一行，便于排查是哪张资源没取到
        print(f"   [内联] {len(failures)} 个资源未获取，已降级", flush=True)
    return html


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


# ==================== 章节号检索与导出（2026-12 改造）====================
# 由「直接打开已存 URL」改为「按章节号搜索定位」，并自动带出该手册的 EB/MT 附件。
# 实测依据：
#   - 完整章节号搜索首条即目标文档（12 样本命中 11，唯一例外是 "FIG ." 含空格）。
#   - 截断章节号会命中 AWM/TEM，必须用完整号。
#   - 附件在手册页的 Angular scope vm.alContent 中，含 trId 与 trLabel。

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

# 页面标题（用于校验搜索结果是否为期望文档）
DOC_TITLE_JS = "() => (document.title || '')"


# 结果校验用的类型标识（与 src/reqman/services/manual_chapter.py 保持一致）
_TYPE_MARKER = {"AMM": "AMM", "IPC": "IPC-"}


def _open_document(page, base_url: str, doc_item: str) -> None:
    """按文档 itemId 拼出标准文档地址并打开。

    文档地址格式（与 AirNavX 实际路由一致）：
      /document/{revisionItemId}/toc?itemId={docItem}&itemType=DATAMODULE&wc={wc}
    revisionItemId 取 itemId 的前缀部分（如 802491_SGML_C），
    wc 用「机型 + 定制 + 文档类型」的通用组合。
    """
    # revisionItemId 形如 "802491_SGML_C"：itemId 中去掉最后的 EN 文档号段
    parts = doc_item.split("_")
    revision = "_".join(parts[:3]) if len(parts) >= 3 else doc_item
    wc = "actype:A318;actype:A319;actype:A320;actype:A321;customization:CSC;doctype:AMM"
    url = (f"{base_url.rstrip('/')}/document/{revision}/toc"
           f"?itemId={doc_item}&itemType=DATAMODULE&wc={wc}")
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(1500)


def search_document(page, base_url: str, keyword: str, manual_type: str,
                    chapter: str, timeout_ms: int = 30000) -> None:
    """按章节号搜索并打开目标文档；首条结果强校验，不通过则报错。

    校验同时要求「类型标识」与「完整章节号」出现，避免像早期版本那样
    匹配不到就静默取第一条（可能导错文档）。
    """
    page.goto(base_url.rstrip("/") + SEARCH_URL_PATH, wait_until="domcontentloaded")
    page.wait_for_timeout(2000)
    box = page.get_by_role("textbox", name=SEARCH_BOX_NAME).first
    box.wait_for(state="visible", timeout=timeout_ms)
    box.click()
    box.fill(keyword)
    page.get_by_role("button", name="Search", exact=True).first.click()

    cards = page.locator(RESULT_CARD)
    try:
        cards.first.wait_for(state="visible", timeout=timeout_ms)
    except Exception as exc:
        raise RuntimeError(
            f"搜索无结果（该章节号在 AirNavX 中未收录或未建索引）：{keyword}"
        ) from exc
    first_text = (cards.first.inner_text() or "").replace("\n", " ")
    upper = first_text.upper()
    marker = _TYPE_MARKER.get(manual_type, "")
    want = chapter.replace(" ", "").upper()
    if (marker and marker not in upper) or want not in upper.replace(" ", ""):
        raise RuntimeError(f"首条结果与章节号不匹配（{chapter}）：{first_text[:90]}")

    # 卡片的 id 属性即文档 itemId；直接用它拼文档地址，比点卡片可靠
    # （点卡片只会加 #HW_n 锚点，不触发导航）
    doc_item = (cards.first.get_attribute("id") or "").strip()
    if not doc_item:
        raise RuntimeError("搜索结果卡片缺少文档标识（id），无法打开文档")
    _open_document(page, base_url, doc_item)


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


def read_attachments(page) -> list[dict]:
    """读取当前手册页的附件清单（EB/MT）。无附件返回空列表。"""
    try:
        items = page.evaluate(READ_ATTACHMENTS_JS) or []
    except Exception:  # noqa: BLE001 - 页面切换中可能取不到
        return []
    # 只保留可用的（有 trId），DOM 兜底项无 trId 无法下载
    return [it for it in items if it.get("trId")]


def build_attachment_url(page, tr_id: str) -> str:
    """由手册页 URL 与附件 trId 拼出附件地址（itemType=TRSOL）。

    实测：maximize?itemFormat=BINARY&revisionItemId={手册itemId}
          &itemId={trId}&itemType=TRSOL&wc={手册wc}&context=document&viewMinimize=false
    """
    from urllib.parse import parse_qs, urlsplit

    parts = urlsplit(page.url)
    query = parse_qs(parts.query)
    doc_item = (query.get("itemId") or [""])[0]
    wc = (query.get("wc") or [""])[0]
    origin = f"{parts.scheme}://{parts.netloc}"
    return (f"{origin}{parts.path.rsplit('/document', 1)[0]}/maximize?itemFormat=BINARY"
            f"&revisionItemId={doc_item}&itemId={tr_id}&itemType=TRSOL"
            f"&wc={wc}&context=document&viewMinimize=false")


def download_attachment(page, tr_id: str, dest_path) -> int:
    """下载单个附件 PDF，返回字节数。

    附件页是内嵌 PDF（embed），在页面上下文 fetch 可自动带会话 Cookie，
    拿到的是出版商原始 PDF，无需打印或渲染。
    """
    url = build_attachment_url(page, tr_id)
    page.goto(url, wait_until="domcontentloaded")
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

"""详情查看统一（v3.10.2）：一份渲染 + 一份弹窗，日志页只做入口链接。

背景：详情渲染曾按页复制（清单页 4 份 + 日志页 3 份），每次改字段要同步 7 处，
日志页经常落后于清单页。现统一到 static/js/detail.js，弹窗集中在 base.html。
"""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = ROOT / "src" / "reqman" / "templates"
CARDS = TEMPLATES / "cards"
DETAIL_JS = ROOT / "src" / "reqman" / "static" / "js" / "detail.js"
REQMAN_JS = ROOT / "src" / "reqman" / "static" / "js" / "reqman.js"

PAGES = ["list.html", "sets.html", "cancelled.html", "aircraft.html", "logs.html"]


def _js() -> str:
    return DETAIL_JS.read_text(encoding="utf-8")


def _tpl(name: str) -> str:
    return (CARDS / name).read_text(encoding="utf-8")


class TestSharedModuleExists:
    def test_module_registered(self):
        js = _js()
        assert "window.ReqManDetail" in js
        assert "open:" in js
        assert "register:" in js

    def test_three_types_supported(self):
        js = _js()
        for kind in ("card", "set", "aircraft"):
            assert f"{kind}: function (id)" in js, f"缺少 {kind} 端点"

    def test_endpoints_point_to_detail_apis(self):
        js = _js()
        assert "'/card/' + id" in js
        assert "'/card/sets/' + id" in js
        assert "'/card/aircraft/' + id" in js

    def test_missing_record_is_handled(self):
        """记录已删除时给出明确提示，而不是空白或报错。"""
        js = _js()
        assert "该记录已删除" in js
        assert "showMissing" in js

    def test_cancelled_card_renders_extra_block(self):
        js = _js()
        assert "d.cancelled" in js
        assert "作废信息" in js
        assert "cancelled_at" in js


class TestPagesDelegate:
    @pytest.mark.parametrize("page", PAGES)
    def test_page_uses_shared_detail(self, page):
        assert "ReqManDetail.open" in _tpl(page), f"{page} 未使用共享详情"

    @pytest.mark.parametrize("page", PAGES)
    def test_page_has_no_detail_renderer(self, page):
        src = _tpl(page)
        for fn in ("showDetail", "showSetDetail", "showAcDetail",
                   "renderCardPreview", "renderSetPreview", "renderAircraftPreview"):
            assert f"function {fn}(" not in src, f"{page} 仍自带 {fn}"

    @pytest.mark.parametrize("page", PAGES)
    def test_page_has_no_own_detail_modal(self, page):
        assert 'id="detailModal"' not in _tpl(page), f"{page} 仍自带详情弹窗"

    @pytest.mark.parametrize("page", ["list.html", "sets.html", "cancelled.html", "aircraft.html"])
    def test_no_embedded_full_table(self, page):
        """详情改按 ID 取数后，页面不应再把整表序列化进 HTML。"""
        src = _tpl(page)
        assert not re.search(r"var (cards|sets|ac_list) = \[\{%", src), f"{page} 仍内嵌整表数据"


class TestSharedModal:
    def test_modal_defined_once(self):
        base = (TEMPLATES / "base.html").read_text(encoding="utf-8")
        assert base.count('id="detailModal"') == 1

    def test_detail_js_loaded(self):
        base = (TEMPLATES / "base.html").read_text(encoding="utf-8")
        assert "js/detail.js" in base

    def test_footer_delete_left_of_gap_and_edit(self):
        base = (TEMPLATES / "base.html").read_text(encoding="utf-8")
        footer = re.search(r'<div class="modal-footer detail-footer">([\s\S]*?)</div>', base)
        assert footer, "未找到 detail-footer"
        block = footer.group(1)
        assert block.index("detailDeleteBtn") < block.index("detail-footer-gap") < block.index("detailEditBtn")

    def test_restore_button_hidden_by_default(self):
        """恢复按钮仅作废卡出现，默认隐藏以免正常卡看到无效按钮。"""
        base = (TEMPLATES / "base.html").read_text(encoding="utf-8")
        m = re.search(r'<button[^>]*id="detailRestoreBtn"[^>]*>', base)
        assert m and "d-none" in m.group(0), "恢复按钮应默认隐藏"

    def test_global_confirm_cancel_closes_modal(self):
        """公共确认框取消必须 resolve(false) 并主动关闭，不能只结束 Promise。"""
        base = (TEMPLATES / "base.html").read_text(encoding="utf-8")
        js = REQMAN_JS.read_text(encoding="utf-8")

        assert 'id="globalConfirmModal"' in base
        assert 'data-role="cancel"' in base
        assert "function onCancelClick() { finish(false, true); }" in js
        assert "function onModalHidden() { finish(false, false); }" in js
        assert "if (hideModal) bsModal.hide();" in js
        assert "var settled = false;" in js


class TestCancelledOverrides:
    """作废页保留内联编辑与恢复，并指向「彻底删除」接口。"""

    def test_registers_card_overrides(self):
        src = _tpl("cancelled.html")
        assert "ReqManDetail.register('card'" in src
        for key in ("edit:", "restore:", "deleteUrl:", "deleteConfirm:"):
            assert key in src, f"作废页未覆盖 {key}"

    def test_delete_uses_cancelled_endpoint(self):
        src = _tpl("cancelled.html")
        assert "/card/cancelled/" in src
        assert "'/delete'" in src

    def test_edit_restore_take_record(self):
        """改为接收记录对象，不再依赖页面内嵌数组。"""
        src = _tpl("cancelled.html")
        assert "function openEdit(d)" in src
        assert "function restoreCard(d)" in src
        assert "findCard" not in src


class TestModalStacking:
    """弹窗叠放：详情弹窗必须先于页面内容，后开的弹窗才能盖住它。

    Bootstrap 弹窗 z-index 相同，叠放由 DOM 顺序决定。详情弹窗最初放在页面内容
    之后，作废页的内联编辑弹窗、恢复/删除确认框都被它盖住，按钮看起来失效。
    根因是位置，不是时序——把详情弹窗前移即可，无需等待关闭动画。
    """

    def test_detail_modal_precedes_page_content(self):
        base = (TEMPLATES / "base.html").read_text(encoding="utf-8")
        detail_at = base.index('id="detailModal"')
        content_at = base.index("{% block content %}")
        assert detail_at < content_at, "详情弹窗必须在页面内容之前，否则会盖住页面内弹窗"

    def test_confirm_modal_follows_content(self):
        """全局确认框在内容之后，因此也盖在详情弹窗之上。"""
        base = (TEMPLATES / "base.html").read_text(encoding="utf-8")
        assert base.index('id="globalConfirmModal"') > base.index("{% block content %}")

    def test_actions_call_handlers_directly(self):
        """无需等待关闭动画：动作直接执行，由 DOM 顺序保证新弹窗在上层。"""
        js = _js()
        assert "closeThen" not in js, "不应再依赖等待弹窗关闭的时序技巧"
        assert "acts.edit(d)" in js
        assert "acts.restore(d)" in js

    def test_delete_hides_detail_before_confirm(self):
        """删除后不应还停在已删记录的详情上。"""
        js = _js()
        idx_hide = js.index("hideModal();")
        idx_del = js.index("ListUI.delFrom(self)")
        assert idx_hide < idx_del


class TestRequestRobustness:
    """请求竞态与超时：避免显示错误记录、避免永久停在「加载中」。"""

    def test_stale_response_discarded(self):
        js = _js()
        assert "var reqSeq = 0;" in js
        assert "++reqSeq" in js
        assert js.count("myReq !== reqSeq") >= 2, "成功与失败分支都要丢弃过期响应"

    def test_timeout_uses_race_not_only_abort(self):
        """只依赖 abort() 时，请求被包装就会失效，必须另有竞速兜底。"""
        js = _js()
        assert "REQUEST_TIMEOUT_MS" in js
        assert "Promise.race([request, timeoutPromise])" in js
        assert "AbortController" in js

    def test_deleted_and_failed_are_distinct(self):
        """「记录已删除」与「加载失败/超时」不能混为一谈，否则误导排查。"""
        js = _js()
        assert "function showMissing(" in js
        assert "function showLoadError(" in js
        assert "该记录已删除" in js
        assert "加载超时" in js
        assert "加载失败" in js

    def test_404_maps_to_missing(self):
        js = _js()
        assert "err.status === 404" in js


class TestCancelledRecordActions:
    """未注册作废语义的页面（如日志页）打开作废卡时，动作必须换成语义正确的。"""

    def test_detects_page_without_cancelled_semantics(self):
        js = _js()
        assert "pageHandlesCancelled" in js
        assert "typeof acts.restore === 'function'" in js

    def test_edit_redirects_to_cancelled_page(self):
        js = _js()
        assert "去作废页编辑" in js
        assert "'/card/cancelled'" in js

    def test_delete_uses_cancelled_endpoint_and_warning(self):
        js = _js()
        assert "/card/cancelled/' + d.id + '/delete" in js
        assert "删除后不可恢复" in js

    def test_cancelled_page_still_overrides(self):
        """作废页自身仍走内联编辑与恢复，不被上面的通用处理覆盖。"""
        src = _tpl("cancelled.html")
        assert "restore: function (d) { restoreCard(d); }" in src


class TestLabelFallbacks:
    def test_macro_has_label_fallback(self):
        """漏传 labels 时下拉不能变成空选项（静默失效）。"""
        tpl = (TEMPLATES / "macros" / "tables.html").read_text(encoding="utf-8")
        assert "{'AMM': 'AMM', 'IPC': 'IPC'}" in tpl, "缺少 labels 兜底字典"

    def test_macro_renders_options_without_labels(self):
        """实证：不传 labels 也能渲染出选项。"""
        from jinja2 import Environment, FileSystemLoader

        env = Environment(loader=FileSystemLoader(str(TEMPLATES)))
        tpl = env.from_string(
            '{% import "macros/tables.html" as t %}'
            '{{ t.manual_row("AMM", "71-13-00-010-010-A", "") }}')
        html = tpl.render()
        assert '<option value="AMM"' in html
        assert '<option value="IPC"' in html

    def test_options_escape_labels(self):
        js = (TEMPLATES.parent / "static" / "js" / "reqman.js").read_text(encoding="utf-8")
        start = js.index("reqmanManualOptions")
        block = js[start:start + 420]
        assert "escapeHtml(key)" in block
        assert "escapeHtml(all[key].label" in block

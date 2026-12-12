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

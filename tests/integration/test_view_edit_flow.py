"""查看/编辑流程 + 日志详情一致性回归（v3.11.0）。

锁定三类需求：
1. 日志详情必须与清单详情字段一致（含参考手册与编写日期）
2. 编辑/删除只在查看弹窗底部，行末不再有操作按钮
3. 工卡清单「所属工卡组」为跳转按钮，且筛选列映射完整
"""
import re
from pathlib import Path

import pytest

TEMPLATES = Path(__file__).resolve().parents[2] / "src" / "reqman" / "templates" / "cards"


def _tpl(name: str) -> str:
    return (TEMPLATES / name).read_text(encoding="utf-8")


def _detail_js() -> str:
    """详情渲染统一在 static/js/detail.js（各清单页与日志页共用）。"""
    js_dir = TEMPLATES.parents[1] / "static" / "js"
    return (js_dir / "detail.js").read_text(encoding="utf-8")


class TestLogsDetailParity:
    """日志页不重复实现详情渲染：统一委托 ReqManDetail，字段自然不会少。

    历史缺陷：日志页曾复制三份渲染函数（工卡/工卡组/飞机），清单页改字段时
    日志页不同步，导致点开日志看不到参考手册等信息。
    """

    def test_logs_page_has_no_renderers(self):
        src = _tpl("logs.html")
        for fn in ("renderCardPreview", "renderSetPreview", "renderAircraftPreview"):
            assert fn not in src, f"日志页仍自带 {fn}，会与清单页漂移"

    def test_logs_page_delegates(self):
        src = _tpl("logs.html")
        assert "ReqManDetail.open" in src, "日志页未委托共享详情"
        assert 'id="previewModal"' not in src, "日志页仍自带弹窗"

    def test_shared_renderer_has_card_fields(self):
        js = _detail_js()
        for field in ("d.manuals", "write_date", "d.tools", "d.materials", "d.remark"):
            assert field in js, f"共享渲染缺少 {field}"

    def test_manual_table_shape(self):
        """参考手册表头只在一处定义，杜绝两页结构不一致。"""
        js = _detail_js()
        assert '<th style="width:14%">类型</th>' in js
        assert '<th style="width:44%">章节号</th>' in js
        assert '<th style="width:42%">标题</th>' in js
        for name in ("list.html", "logs.html"):
            assert "章节号</th>" not in _tpl(name), f"{name} 仍自建手册表"


class TestNoRowLevelActions:
    """行末不再放编辑/删除按钮，只能从查看弹窗进入。"""

    @pytest.mark.parametrize("name", ["list.html", "sets.html", "cancelled.html", "aircraft.html"])
    def test_no_operation_column(self, name):
        assert ">操作</th>" not in _tpl(name), f"{name} 仍有「操作」列"

    @pytest.mark.parametrize("name", ["list.html", "sets.html", "cancelled.html", "aircraft.html"])
    def test_no_row_level_edit_link(self, name):
        src = _tpl(name)
        assert "data-edit-url" not in src, f"{name} 行内仍有编辑入口"
        assert "data-row-action" not in src, f"{name} 行内仍有删除入口"

    def test_shared_footer_has_actions(self):
        """四个按钮只在 base.html 的共享弹窗里定义一次。"""
        base = (TEMPLATES.parent / "base.html").read_text(encoding="utf-8")
        for btn_id in ("detailDeleteBtn", "detailRestoreBtn",
                       "detailEditBtn", "detailModal"):
            assert btn_id in base, f"共享弹窗缺少 {btn_id}"
        # 各页不再自带详情弹窗，避免重复 ID
        for name in ("list.html", "sets.html", "cancelled.html", "aircraft.html", "logs.html"):
            assert 'id="detailModal"' not in _tpl(name), f"{name} 仍自带详情弹窗"

    def test_delete_button_is_leftmost(self):
        """删除按钮独占左侧，与编辑/关闭之间用弹性间隔撑开（防误点）。"""
        base = (TEMPLATES.parent / "base.html").read_text(encoding="utf-8")
        footer = re.search(r'<div class="modal-footer detail-footer">[\s\S]*?</div>', base)
        assert footer, "未找到 detail-footer"
        block = footer.group(0)
        del_at = block.index("detailDeleteBtn")
        gap_at = block.index("detail-footer-gap")
        edit_at = block.index("detailEditBtn")
        assert del_at < gap_at < edit_at, "顺序应为 删除 → 间隔 → 编辑"

    def test_delete_closes_modal_first(self):
        """弹窗内删除必须先关弹窗，否则删除后仍显示已删记录。"""
        js = _detail_js()
        idx_hide = js.index("hideModal();")
        idx_del = js.index("ListUI.delFrom(this)")
        assert idx_hide < idx_del, "删除前未先关闭弹窗"


class TestSetJumpButton:
    """工卡清单「所属工卡组」应为跳转按钮，与行点击区分。"""

    def test_list_has_set_jump_button(self):
        src = _tpl("list.html")
        assert "data-set-jump" in src
        assert "set-jump-btn" in src
        assert "card.set_id" in src, "应按 set_id 判断是否有工卡组"

    def test_jump_stops_propagation(self):
        """点工卡组按钮不能同时触发「查看本工卡」。"""
        src = _tpl("list.html")
        fn = re.search(r"tbl\.addEventListener\('click'[\s\S]*?\n        \}\);", src)
        assert fn, "行点击委托未找到"
        body = fn.group(0)
        jump_at = body.find("data-set-jump")
        stop_at = body.find("stopPropagation")
        assert jump_at >= 0 and stop_at > jump_at, "工卡组分支必须先 stopPropagation"

    def test_jump_targets_sets_page(self):
        assert "/card/sets?open=" in _tpl("list.html")

    def test_sets_page_supports_open_param(self):
        src = _tpl("sets.html")
        assert "URLSearchParams" in src
        assert "get('open')" in src
        assert "ReqManDetail.open('set'" in src, "?open= 应委托共享详情"

    def test_jump_button_has_tooltip(self):
        """title 说明「不会打开本工卡」，降低误点。"""
        assert "不会打开本工卡详情" in _tpl("list.html")


class TestFilterColumnMapping:
    """筛选框必须带 data-col，否则 AppFilter 静默失效（v3.9.0 曾漏掉手册列）。"""

    @staticmethod
    def _mapped_controls(src: str) -> dict:
        m = re.search(r"\[([^\]]*'f\w+:\d+[^\]]*)\]\.forEach", src)
        if not m:
            return {}
        pairs = re.findall(r"'(f\w+):(\d+)'", m.group(1))
        return {k: int(v) for k, v in pairs}

    def test_list_mapping_covers_all_filters(self):
        mapped = self._mapped_controls(_tpl("list.html"))
        for fid in ("fCode", "fDesc", "fCat", "fReminder", "fType", "fSet",
                    "fTool", "fMat", "fMan"):
            assert fid in mapped, f"工卡清单筛选框 {fid} 未映射列"

    def test_list_manual_column_index(self):
        """手册数在第 9 列（0 基），映射必须指向它。"""
        assert self._mapped_controls(_tpl("list.html"))["fMan"] == 9

    def test_sets_mapping_covers_all_filters(self):
        mapped = self._mapped_controls(_tpl("sets.html"))
        for fid in ("fName", "fCat", "fReminder", "fTool", "fMat", "fMan"):
            assert fid in mapped, f"工卡组清单筛选框 {fid} 未映射列"

    def test_sets_manual_column_index(self):
        assert self._mapped_controls(_tpl("sets.html"))["fMan"] == 6

    def test_no_duplicate_mapping_blocks(self):
        """同一页不应有多份映射块（子集覆盖会让人误以为已配置）。"""
        for name in ("list.html", "sets.html"):
            src = _tpl(name)
            blocks = re.findall(r"\['f\w+:\d+'", src)
            assert len(blocks) <= 1, f"{name} 存在多份筛选映射块"


class TestColumnConsistency:
    """表头 / 筛选行 / 数据行 / colspan 必须一致（删列后最容易错位）。"""

    @pytest.mark.parametrize(
        "name,expect",
        [("list.html", 11), ("sets.html", 8), ("cancelled.html", 8), ("aircraft.html", 7)],
    )
    def test_column_count(self, name, expect):
        src = _tpl(name)
        thead = re.search(r"<thead[\s\S]*?</thead>", src).group(0)
        th_rows = re.findall(r"<tr[^>]*>([\s\S]*?)</tr>", thead)
        counts = [len(re.findall(r"<th", r)) for r in th_rows]
        assert all(c == expect for c in counts), f"{name} 表头列数 {counts} != {expect}"

        tbody = re.search(r"<tbody>([\s\S]*?)</tbody>", src).group(1)
        first_tr = re.search(r"<tr[^>]*>([\s\S]*?)</tr>", tbody)
        tds = len(re.findall(r"<td", first_tr.group(1)))
        assert tds == expect, f"{name} 数据行 {tds} 个 td != {expect}"

        colspan = re.findall(r"colspan=(\d+)", src)
        assert str(expect) in colspan, f"{name} 空状态 colspan {colspan} != {expect}"

    @pytest.mark.parametrize("name,col", [("list.html", 10), ("sets.html", 7)])
    def test_default_sort_column_points_to_date(self, name, col):
        """默认排序应指向「新建/编辑日期」列，不能因删列错位。"""
        src = _tpl(name)
        m = re.search(r"AppFilter\.sort\(tbl,\s*(\d+)\)", src)
        assert m and int(m.group(1)) == col, f"{name} 默认排序列错误"

        thead = re.search(r"<thead[\s\S]*?</thead>", src).group(0)
        last_row = re.findall(r"<tr[^>]*>([\s\S]*?)</tr>", thead)[-1]
        ths = re.findall(r"<th[^>]*>([\s\S]*?)</th>", last_row)
        label = re.sub(r"<[^>]+>", "", ths[col]).strip()
        assert "日期" in label, f"{name} 第 {col} 列是「{label}」，不是日期列"


class TestManualTypeLabelParity:
    """类型显示名单一来源：下拉、详情、动态加行必须一致。

    历史缺陷：下拉写「件号」「互换性」，只读展示却是 raw 值 PNR / PNR-IPC。
    """

    @staticmethod
    def _mc():
        from reqman.services import manual_chapter as mc

        return mc

    def test_label_map_covers_all_types(self):
        mc = self._mc()
        assert set(mc.TYPE_LABEL) == set(mc.MANUAL_TYPES)

    def test_labels_are_human_readable(self):
        mc = self._mc()
        assert mc.TYPE_LABEL[mc.TYPE_AMM] == "AMM"
        assert mc.TYPE_LABEL[mc.TYPE_IPC] == "IPC"
        assert mc.TYPE_LABEL[mc.TYPE_PNR] == "件号"
        assert mc.TYPE_LABEL[mc.TYPE_PNR_IPC] == "互换性"

    def test_macro_uses_label_map(self):
        src = _tpl("../macros/tables.html")
        assert "_labels" in src, "宏未接入类型显示名"
        assert ">件号</option>" not in src, "宏内仍有硬编码中文选项"
        assert ">互换性</option>" not in src, "宏内仍有硬编码中文选项"

    def test_forms_pass_labels(self):
        for name in ("form.html", "set_form.html"):
            src = _tpl(name)
            assert "labels=manual_labels" in src, f"{name} 未把类型显示名传给宏"

    def test_dynamic_add_row_uses_meta(self):
        for name in ("form.html", "set_form.html"):
            src = _tpl(name)
            assert "reqmanManualOptions" in src, f"{name} 动态加行未走统一来源"
            assert '<option value="PNR">件号</option>' not in src, f"{name} 动态行仍硬编码"

    def test_base_meta_exposes_label(self):
        tpl = (TEMPLATES.parent / "base.html").read_text(encoding="utf-8")
        start = tpl.index("__REQMAN_MANUAL_META__")
        block = tpl[start:start + 800]
        assert "label:" in block, "前端元数据缺少 label"

    def test_detail_renderer_uses_label_helper(self):
        """详情渲染只在一处，显示名同样只有一处引用。"""
        js = _detail_js()
        assert "reqmanManualLabel(m.type)" in js, "共享渲染未使用统一显示名"
        assert "(escapeHtml(m.type) ||" not in js, "仍直接输出 raw 类型值"
        for name in ("list.html", "sets.html", "cancelled.html", "logs.html"):
            assert "reqmanManualLabel" not in _tpl(name), f"{name} 仍在本地渲染类型名"

    def test_js_helper_exists(self):
        js = (TEMPLATES.parents[1] / "static" / "js" / "reqman.js").read_text(encoding="utf-8")
        assert "window.reqmanManualLabel" in js
        assert "window.reqmanManualOptions" in js

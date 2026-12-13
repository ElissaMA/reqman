"""引用工卡数据（覆盖式复制三份清单）的关键护栏。

历史行为：只把来源工卡的工具/航材**追加**到当前表格，会重复，且不复制参考手册。
现行为：清空后按来源重建工具/航材/参考手册三张表；其余数据保持不变。

行为正确性由 tests/e2e/test_e2e_browser.py::test_reference_copies_three_lists_on_card_forms
覆盖（真实浏览器：先塞脏行再引用，断言行数等于来源、其他字段未被改动）。
本文件只保留「结构上不会退回追加」的低成本护栏，不写纯文案快照式断言
（按 tests/test_page_data_completeness.py 的既定原则：源码字符串存在性易假绿）。
"""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = ROOT / "src" / "reqman" / "templates" / "cards"
JS = ROOT / "src" / "reqman" / "static" / "js" / "reqman.js"


class TestReplaceInsteadOfAppend:
    def test_append_helper_removed_and_replace_clears_table(self):
        js = JS.read_text(encoding="utf-8")
        assert "appendReferenceItems" not in js, "旧的追加实现应已删除"
        block = js[js.index("window.replaceTableRows"):]
        block = block[:block.index("};")]
        assert "tbody.innerHTML = ''" in block or 'tbody.innerHTML = ""' in block, \
            "必须真的清空 tbody，否则退化为追加"

    @pytest.mark.parametrize("name", ["form.html", "set_form.html"])
    def test_page_replaces_three_tables(self, name):
        """三份清单都要替换——旧实现漏了参考手册。"""
        src = (TEMPLATES / name).read_text(encoding="utf-8")
        for table in ("toolTable", "matTable", "manualTable"):
            assert f'window.replaceTableRows("{table}"' in src, f"{name} 未替换 {table}"

    @pytest.mark.parametrize("name", ["form.html", "set_form.html"])
    def test_confirm_checkboxes_synced(self, name):
        """复制后必须同步「无工具/无航材」，否则保存报「请添加工具或确认无工具」。"""
        src = (TEMPLATES / name).read_text(encoding="utf-8")
        assert "confirmNoTools.checked = (nTool === 0)" in src
        assert "confirmNoMats.checked = (nMat === 0)" in src

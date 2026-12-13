"""引用工卡数据（覆盖式复制三份清单）的契约。

历史行为：只把来源工卡的工具/航材**追加**到当前表格，会重复，且不复制参考手册。
现行为：清空后按来源重建工具/航材/参考手册三张表；其余数据保持不变。
"""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = ROOT / "src" / "reqman" / "templates" / "cards"
JS = ROOT / "src" / "reqman" / "static" / "js" / "reqman.js"


def _tpl(name: str) -> str:
    return (TEMPLATES / name).read_text(encoding="utf-8")


def _js() -> str:
    return JS.read_text(encoding="utf-8")


class TestReferenceUiWording:
    @pytest.mark.parametrize("name", ["form.html", "set_form.html"])
    def test_section_renamed_to_card_data(self, name):
        src = _tpl(name)
        assert "引用工卡数据" in src
        assert "引用工具/航材数据" not in src, f"{name} 仍保留旧标题"

    @pytest.mark.parametrize("name", ["form.html", "set_form.html"])
    def test_hint_states_scope(self, name):
        src = _tpl(name)
        assert "仅替换" in src, f"{name} 未说明只替换三份清单"
        assert "保持不变" in src, f"{name} 未说明其他数据保持不变"

    def test_confirm_dialog_is_overwrite(self):
        js = _js()
        assert "确认替换" in js
        assert "确认追加" not in js
        assert "内容会被清空" in js


class TestReplaceInsteadOfAppend:
    def test_append_helper_removed(self):
        js = _js()
        assert "appendReferenceItems" not in js, "旧的追加实现应已删除"

    def test_replace_helper_exists(self):
        js = _js()
        assert "window.replaceTableRows" in js
        # 必须真的清空 tbody，否则就是追加
        block = js[js.index("window.replaceTableRows"):]
        block = block[:block.index("};")]
        assert "tbody.innerHTML = ''" in block or 'tbody.innerHTML = ""' in block

    @pytest.mark.parametrize("name", ["form.html", "set_form.html"])
    def test_page_replaces_three_tables(self, name):
        src = _tpl(name)
        for table in ("toolTable", "matTable", "manualTable"):
            assert f'window.replaceTableRows("{table}"' in src, f"{name} 未替换 {table}"

    @pytest.mark.parametrize("name", ["form.html", "set_form.html"])
    def test_confirm_checkboxes_synced(self, name):
        """复制后必须同步「无工具/无航材」，否则保存报「请添加工具或确认无工具」。"""
        src = _tpl(name)
        assert "confirmNoTools.checked = (nTool === 0)" in src
        assert "confirmNoMats.checked = (nMat === 0)" in src

    @pytest.mark.parametrize("name", ["form.html", "set_form.html"])
    def test_does_not_touch_other_fields(self, name):
        """本轮只复制三份清单：不得改写专业/提醒/备注/名称等字段。"""
        src = _tpl(name)
        assert "applyReferenceCard" in src
        block = src[src.index("function applyReferenceCard"):]
        block = block[:block.index("function fillItemRow")]
        for forbidden in ("category", "reminder_type", "write_date", "remark", "task_name"):
            assert forbidden not in block, f"{name} 的复制逻辑不应改动 {forbidden}"

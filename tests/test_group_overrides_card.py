"""组数据覆盖组内工卡：工具/航材/手册三者统一（v3.8.0）。"""

from reqman.services.card_service import CardService


class TestGroupOverridesCard:
    """工卡组内的工卡数据与组相同，输出时一律以组为准。

    2026-12 前为「组 ∪ 卡自身去重合并」，手册分支靠已废弃的 url 字段判空
    （url 恒空 → 实际必然覆盖），属隐式行为；v3.8.0 统一为显式覆盖。
    """

    @staticmethod
    def _item():
        return {
            "tools": [{"device_name": "卡工具", "part_number": "P-CARD"}],
            "materials": [{"material_name": "卡航材", "part_number": "M-CARD"}],
            "manuals": [{"type": "AMM", "chapter": "99-99-99-999-999-Z", "label": "卡手册"}],
        }

    def test_group_overrides_all_three(self):
        """组有数据时，工具/航材/手册全部替换为组的数据。

        关键：卡自身与组带有**不同**项。旧逻辑（组 ∪ 卡去重合并）会得到 2 项，
        覆盖语义只应剩 1 项——这是本测试能抓住回归的原因。
        """
        item = self._item()
        CardService._merge_item_resources(
            item,
            [{"device_name": "组工具", "part_number": "P-GROUP"}],
            [{"material_name": "组航材", "part_number": "M-GROUP"}],
            [{"type": "AMM", "chapter": "71-13-00-010-010-A", "label": "组手册"}],
        )
        assert len(item["tools"]) == 1, f"应只剩组的工具，实际 {item['tools']}"
        assert [t["device_name"] for t in item["tools"]] == ["组工具"]
        assert len(item["materials"]) == 1, f"应只剩组的航材，实际 {item['materials']}"
        assert [m["material_name"] for m in item["materials"]] == ["组航材"]
        assert len(item["manuals"]) == 1, f"应只剩组的手册，实际 {item['manuals']}"
        assert [m["chapter"] for m in item["manuals"]] == ["71-13-00-010-010-A"]

    def test_empty_group_keeps_card_data(self):
        """组未配某项时保留工卡自身数据，不误清空。"""
        item = self._item()
        CardService._merge_item_resources(item, [], [], [])
        assert [t["device_name"] for t in item["tools"]] == ["卡工具"]
        assert [m["material_name"] for m in item["materials"]] == ["卡航材"]
        assert [m["chapter"] for m in item["manuals"]] == ["99-99-99-999-999-Z"]

    def test_shared_manuals_none_keeps_card(self):
        """shared_manuals 为 None（调用方未提供）时不动工卡手册。"""
        item = self._item()
        CardService._merge_item_resources(item, [], [], None)
        assert [m["chapter"] for m in item["manuals"]] == ["99-99-99-999-999-Z"]

    def test_no_url_field_dependency(self):
        """覆盖不依赖 url 字段（该字段已于 2026-12 废弃）。"""
        item = {
            "tools": [],
            "materials": [],
            "manuals": [{"type": "AMM", "chapter": "71-13-00-010-010-A", "label": "x"}],
        }
        CardService._merge_item_resources(
            item, [], [], [{"type": "IPC", "chapter": "24-21-51-81B", "label": "组"}])
        assert len(item["manuals"]) == 1
        assert item["manuals"][0]["chapter"] == "24-21-51-81B"

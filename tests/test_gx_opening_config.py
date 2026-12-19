"""开工和收尾构型（GX）自动匹配。"""

from reqman.services.work_package_matcher import (
    _pick_gx_items,
    match_work_package_items,
)


def _items():
    return [
        {"task_code": "M-001", "task_name": "普通卡", "category": "电子",
         "task_type": "", "remark": "", "source": "例行"},
    ]


class TestGxInjection:
    """GX 是自编构型数据源：不参与检查、不计工卡数，但默认随包匹配。"""

    def _add_gx(self, store, code, name, category="发动机", manuals=None, tools=None):
        card = store.add(task_code=code, task_name=name, category=category)
        store.update(card["id"], manuals=manuals or [], tools=tools or [])
        return store.get(card["id"])

    def test_engine_matched_by_suffix(self, json_store, card_service):
        """发动机按 airplane_info.engine 精确匹配 GX-{engine}。"""
        self._add_gx(json_store, "GX-V2500-A5", "开工和收尾构型-V2500",
                     manuals=[{"type": "AMM", "chapter": "71-13-00-010-010-A", "label": "风扇包皮开"}])
        self._add_gx(json_store, "GX-CFM56-5B", "CFM构型")

        picked = _pick_gx_items(json_store, {"engine": "V2500-A5"})
        codes = {p["task_code"] for p in picked}
        assert "GX-V2500-A5" in codes
        assert "GX-CFM56-5B" not in codes, "CFM 卡不应匹配 V2500 飞机"

    def test_fixed_cards_always_included(self, json_store):
        """机体/电子固定卡不依赖发动机型号。"""
        self._add_gx(json_store, "GX-JT", "机体构型", category="机体")
        self._add_gx(json_store, "GX-DZ", "电子构型", category="电子")

        picked = _pick_gx_items(json_store, {"engine": "PW1100"})
        codes = {p["task_code"] for p in picked}
        assert {"GX-JT", "GX-DZ"} <= codes

    def test_engine_empty_still_gets_fixed(self, json_store):
        """没有发动机信息时，仍带上机体/电子固定卡。"""
        self._add_gx(json_store, "GX-JT", "机体构型", category="机体")
        picked = _pick_gx_items(json_store, {})
        assert {p["task_code"] for p in picked} == {"GX-JT"}

    def test_missing_gx_is_silent(self, json_store):
        """某型号未录入 GX 卡时不报错，返回空。"""
        assert _pick_gx_items(json_store, {"engine": "LEAP-1A"}) == []

    def test_cancelled_gx_skipped(self, json_store):
        """GX 卡被库级作废时不注入。"""
        card = self._add_gx(json_store, "GX-V2500-A5", "V2500构型")
        json_store.mark_cancelled(card["id"], source="full_version", set_name="")
        assert _pick_gx_items(json_store, {"engine": "V2500-A5"}) == []

    def test_gx_appended_to_matched_with_flag(self, json_store, card_service):
        """GX 追加进 matched，带 is_gx 标记，且不套用三块确认检查。"""
        gx = self._add_gx(json_store, "GX-V2500-A5", "开工和收尾构型-V2500",
                          manuals=[{"type": "AMM", "chapter": "71-13-00-010-010-A", "label": "x"}])
        # 故意不设置 tools_confirmed/materials_confirmed/reminder_confirmed
        json_store.update(gx["id"], tools_confirmed=False, materials_confirmed=False,
                          reminder_confirmed=False)

        matched, _new, _cancelled = match_work_package_items(
            _items(), json_store, card_service, {"engine": "V2500-A5"})

        gx_items = [m for m in matched if m.get("is_gx")]
        assert len(gx_items) == 1, "GX 应出现在 matched 中"
        item = gx_items[0]
        assert item["status"] == "matched", "GX 不参与确认检查，应直接 matched"
        assert item["is_gx"] is True
        assert item["manuals"], "GX 的手册必须带出"

    def test_gx_tools_and_materials_flow_through(self, json_store, card_service):
        """GX 后续录入的工具/航材也要自动带出。"""
        self._add_gx(json_store, "GX-V2500-A5", "V2500构型",
                     tools=[{"device_name": "风扇包皮撑杆", "part_number": "X-1",
                                  "quantity": "2", "remark": "", "usage_type": "必须使用"}])
        matched, _, _ = match_work_package_items([], json_store, card_service,
                                                 {"engine": "V2500-A5"})
        item = next(m for m in matched if m.get("is_gx"))
        assert len(item["tools"]) == 1
        assert item["tools"][0]["device_name"] == "风扇包皮撑杆"


    def test_gx_tj_special_inspection_fixed_for_all_engines(self, json_store, card_service):
        """GX-TJ 特检开工构型与 JT/DZ 同为固定卡：不按机型区分，默认随包匹配。"""
        self._add_gx(json_store, "GX-TJ", "开工和收尾构型-特检", category="特检",
                     manuals=[{"type": "AMM", "chapter": "72-00-00-290-811-A", "label": "孔探"}])
        self._add_gx(json_store, "GX-PW1100", "PW构型")
        self._add_gx(json_store, "GX-V2500-A5", "V2500构型")
        self._add_gx(json_store, "GX-CFM56-5B", "CFM构型")

        for eng in ("PW1100", "V2500-A5", "CFM56-5B", ""):
            picked = _pick_gx_items(json_store, {"engine": eng} if eng else {})
            by_code = {item["task_code"]: item for item in picked}
            assert "GX-TJ" in by_code, f"engine={eng!r} 应默认带 GX-TJ"
            item = by_code["GX-TJ"]
            assert item["category"] == "特检"
            assert item["is_gx"] is True
            assert item["manuals"] and item["manuals"][0]["chapter"] == "72-00-00-290-811-A"

    def test_gx_tj_flows_to_special_inspection_manuals(self, json_store, card_service):
        """GX-TJ 以特检 GX 项进入 matched 后，特检手册聚合可导出其开工构型手册。"""
        self._add_gx(json_store, "GX-TJ", "开工和收尾构型-特检", category="特检",
                     manuals=[{"type": "AMM", "chapter": "72-00-00-290-811-A", "label": "孔探"}])

        matched, _new, _cancelled = match_work_package_items(
            [], json_store, card_service, {"engine": "PW1100"})
        item = next(m for m in matched if m["task_code"] == "GX-TJ")
        assert item["category"] == "特检" and item["is_gx"] is True
        assert item["status"] == "matched"

        from reqman.services.manuals_service import collect_manuals
        groups = collect_manuals(json_store, {"matched": matched}, "特检")
        assert any(g.get("task_code") == "GX-TJ" and len(g.get("manuals") or []) == 1
                   for g in groups), groups


class TestGxNotCountedAsCard:
    """GX 不计入预览工卡数。"""

    def test_is_gx_excluded_from_count(self, json_store, card_service):
        gx = json_store.add(task_code="GX-V2500-A5", task_name="V2500构型", category="发动机")
        json_store.update(gx["id"], manuals=[])
        matched, _, _ = match_work_package_items([], json_store, card_service,
                                                 {"engine": "V2500-A5"})
        total = len(matched)
        counted = len([m for m in matched if not m.get("is_gx")])
        assert total >= 1 and counted == 0, "GX 不应计入工卡数"

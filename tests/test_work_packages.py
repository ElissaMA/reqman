"""工作包功能测试"""
import pytest

from reqman.models.json_store import JsonStore, WorkPackageLimitError


class TestWorkPackages:
    def test_save_work_package(self, json_store: JsonStore):
        """新增工作包"""
        data = {"reg": "B-1234", "description": "A320定检", "date": "2026.07.22", "all_items": []}
        result = json_store.save_work_package(data)
        assert "package_id" in result
        assert len(json_store.get_work_packages()) == 1

    def test_save_empty_meta_rejected(self, json_store: JsonStore):
        """空键护栏：机号+描述均缺失拒绝入库，防止同空键包互相覆盖丢清单"""
        with pytest.raises(ValueError, match="机号与描述均缺失"):
            json_store.save_work_package({"reg": "", "description": "", "date": "2026.07.22"})
        # 空白串同样拒绝；已有正常包不受影响
        with pytest.raises(ValueError):
            json_store.save_work_package({"reg": "  ", "description": "", "date": "2026.07.22"})
        json_store.save_work_package({"reg": "B-1234", "description": "包1", "date": "2026.07.22"})
        assert len(json_store.get_work_packages()) == 1

    def test_save_work_package_update(self, json_store: JsonStore):
        """更新已存在的工作包（相同 reg+description+date 才视为同日重传覆盖）。

        不同日期是同一架飞机的另一次定检，必须保留为独立工作包
        （历史行为按 reg+description 覆盖会静默丢失前一次数据）。
        """
        data1 = {"reg": "B-1234", "description": "A320定检", "date": "2026.07.22", "all_items": []}
        json_store.save_work_package(data1)
        data2 = {"reg": "B-1234", "description": "A320定检", "date": "2026.07.23", "all_items": [{"code": "NEW"}]}
        json_store.save_work_package(data2)
        wps = json_store.get_work_packages()
        assert len(wps) == 2
        assert {w["date"] for w in wps} == {"2026.07.22", "2026.07.23"}

    def test_save_work_package_same_date_overwrites(self, json_store: JsonStore):
        """同 reg+description+date → 保留同日重传覆盖语义，复用 package_id。"""
        first = json_store.save_work_package(
            {"reg": "B-1234", "description": "A320定检", "date": "2026.07.22", "all_items": []})
        again = json_store.save_work_package(
            {"reg": "B-1234", "description": "A320定检", "date": "2026.07.22",
             "all_items": [{"code": "NEW"}]})
        wps = json_store.get_work_packages()
        assert len(wps) == 1
        assert again["package_id"] == first["package_id"]
        assert wps[0]["all_items"] == [{"code": "NEW"}]

    def test_get_work_packages(self, json_store: JsonStore):
        """获取所有工作包（按日期升序）"""
        json_store.save_work_package({"reg": "B-1234", "description": "包1", "date": "2026.07.22"})
        json_store.save_work_package({"reg": "B-5678", "description": "包2", "date": "2026.07.20"})
        wps = json_store.get_work_packages()
        assert len(wps) == 2
        # 按日期升序排列
        assert wps[0]["date"] <= wps[1]["date"]

    def test_get_work_package(self, json_store: JsonStore):
        """获取单个工作包"""
        data = json_store.save_work_package({"reg": "B-1234", "description": "测试", "date": "2026.07.22"})
        wp = json_store.get_work_package(data["package_id"])
        assert wp is not None
        assert wp["reg"] == "B-1234"

    def test_get_work_package_not_found(self, json_store: JsonStore):
        """获取不存在的工作包返回None"""
        assert json_store.get_work_package("nonexistent") is None

    def test_delete_work_package(self, json_store: JsonStore):
        """删除工作包"""
        data = json_store.save_work_package({"reg": "B-1234", "description": "测试", "date": "2026.07.22"})
        assert json_store.delete_work_package(data["package_id"]) is True
        assert len(json_store.get_work_packages()) == 0

    def test_delete_work_package_not_found(self, json_store: JsonStore):
        """删除不存在的工作包返回False"""
        assert json_store.delete_work_package("nonexistent") is False

    def test_work_package_limit_10(self, json_store: JsonStore):
        """工作包数量超过10个时保留最新10个"""
        for i in range(12):
            json_store.save_work_package({"reg": f"B-{i:04d}", "description": f"包{i}", "date": f"2026.07.{i:02d}"})
        wps = json_store.get_work_packages()
        assert len(wps) == 10

    def test_work_package_id_auto_generate(self, json_store: JsonStore):
        """未提供package_id时自动生成UUID"""
        data = json_store.save_work_package({"reg": "B-1234", "description": "测试", "date": "2026.07.22"})
        assert len(data["package_id"]) > 0


# ---------- 超限不静默丢数据（原 test_batch2_critical C3） ----------
def _limit_pkg(reg, desc, date, codes=()):
    return {"reg": reg, "description": desc, "date": date,
            "all_items": [{"task_code": c} for c in codes]}


class TestWorkPackageLimitExplicit:
    def test_over_limit_old_package_raises(self, json_store: JsonStore):
        """补传日期早于全部保留包的包 → 抛错，而不是返回 package_id 却已丢弃。"""
        for i in range(10):
            json_store.save_work_package(_limit_pkg(f"B-{i}", "X", f"2026-12-{10 + i:02d}"))
        assert len(json_store.get_work_packages()) == 10

        with pytest.raises(WorkPackageLimitError):
            json_store.save_work_package(_limit_pkg("B-OLD", "OLD", "2026-01-01"))

        # 库内容未被破坏，仍是原 10 个
        assert len(json_store.get_work_packages()) == 10
        assert not any(w["reg"] == "B-OLD" for w in json_store.get_work_packages())

    def test_over_limit_newest_still_saved(self, json_store: JsonStore):
        """日期最新的包可正常保存，并淘汰最旧的一个。"""
        for i in range(10):
            json_store.save_work_package(_limit_pkg(f"B-{i}", "X", f"2026-01-{10 + i:02d}"))
        saved = json_store.save_work_package(_limit_pkg("B-NEW", "NEW", "2027-01-01"))

        assert json_store.get_work_package(saved["package_id"]) is not None
        assert len(json_store.get_work_packages()) == 10
        # 最旧的 B-0（2026-01-10）应被淘汰
        assert not any(w["reg"] == "B-0" for w in json_store.get_work_packages())

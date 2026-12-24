"""工作包功能测试"""
import json

import pytest

from reqman.models.json_store import JsonStore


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

    def test_find_identity_normalized_and_replace_group(self, json_store: JsonStore, tmp_path):
        from reqman.blueprints.packages_bp import _persist_package
        from reqman.models.json_store import WorkPackageReplaceConfirmationRequired
        from reqman.services.work_package_artifacts import delete_work_package_artifacts

        old1 = json_store.save_work_package({
            "reg": "B-1234", "description": "40A", "date": "2026.12.23", "all_items": [{"id": 1}]})
        old2 = json_store.save_work_package({
            "reg": "b-1234 ", "description": "40a", "date": "2026.12.24", "all_items": [{"id": 2}]})
        json_store.save_work_package({
            "reg": "B-9999", "description": "OTHER", "date": "2026.12.24", "all_items": []})

        matches = json_store.find_work_package_identity(" B-1234 ", "40a")
        assert {w["package_id"] for w in matches} == {old1["package_id"], old2["package_id"]}

        output_dir = tmp_path / "output"
        output_dir.mkdir()
        report1 = output_dir / f"amro_pkg_version_report_{old1['package_id']}.xlsx"
        report2 = output_dir / f"amro_pkg_version_report_{old2['package_id']}.xlsx"
        unrelated = output_dir / "other-report.xlsx"
        status_file = output_dir / "last_query_package_version.json"
        report1.write_bytes(b"old1")
        report2.write_bytes(b"old2")
        unrelated.write_bytes(b"keep")
        status_file.write_text(json.dumps({
            "download_url": f"/generate/package-version-report?package_id={old1['package_id']}",
            "data": {"package_id": old1["package_id"]},
        }), encoding="utf-8")

        cleanup = delete_work_package_artifacts(
            [old1["package_id"], old2["package_id"]], output_dir=output_dir)
        assert not cleanup["errors"]
        assert not report1.exists()
        assert not report2.exists()
        assert not status_file.exists()
        assert unrelated.exists()

        incoming = {
            "reg": "B-1234", "description": "40A", "date": "2026.12.25",
            "aircraft_info": {"package": "REV-NEW"}, "all_items": [{"id": 3}],
        }
        with pytest.raises(WorkPackageReplaceConfirmationRequired):
            _persist_package(json_store, incoming)

        replaced = _persist_package(json_store, incoming, confirm_replace=True)
        # 新日期版本是全新工作包：删除旧包且不复用旧 package_id。
        assert replaced["package_id"]
        assert replaced["package_id"] not in {old1["package_id"], old2["package_id"]}
        assert json_store.get_work_package(old1["package_id"]) is None
        assert json_store.get_work_package(old2["package_id"]) is None
        identity = json_store.find_work_package_identity("B-1234", "40A")
        assert len(identity) == 1
        assert identity[0]["package_id"] == replaced["package_id"]
        assert identity[0]["date"] == "2026.12.25"
        assert identity[0]["all_items"] == [{"id": 3}]
        assert len(json_store.get_work_packages()) == 2

    def test_delete_work_package_tree_cleans_db_and_artifacts(self, json_store: JsonStore, tmp_path):
        from reqman.services.work_package_artifacts import delete_work_package_tree

        wp = json_store.save_work_package({
            "reg": "B-8960", "description": "40A", "date": "2026.12.24", "all_items": []})
        report = tmp_path / f"amro_pkg_version_report_{wp['package_id']}.xlsx"
        report.write_bytes(b"report")

        result = delete_work_package_tree(
            json_store, wp["package_id"], reason="expired", output_dir=tmp_path)

        assert result is not None
        assert result["db_deleted"] is True
        assert result["reason"] == "expired"
        assert json_store.get_work_package(wp["package_id"]) is None
        assert not report.exists()

    def test_cleanup_orphan_work_package_artifacts(self, json_store: JsonStore, tmp_path):
        from reqman.services.work_package_artifacts import cleanup_orphan_work_package_artifacts

        existing = json_store.save_work_package({
            "reg": "B-1234", "description": "46A", "date": "2026.12.24", "all_items": []})
        existing_id = existing["package_id"]
        orphan_id = "11111111-2222-3333-4444-555555555555"

        existing_report = tmp_path / f"amro_pkg_version_report_{existing_id}.xlsx"
        orphan_report = tmp_path / f"amro_pkg_version_report_{orphan_id}.xlsx"
        status_file = tmp_path / "last_query_package_version.json"
        unrelated = tmp_path / "other-report.xlsx"
        existing_report.write_bytes(b"existing")
        orphan_report.write_bytes(b"orphan")
        unrelated.write_bytes(b"keep")
        status_file.write_text(json.dumps({
            "download_url": f"/generate/package-version-report?package_id={orphan_id}",
            "data": {"package_id": orphan_id},
        }), encoding="utf-8")

        result = cleanup_orphan_work_package_artifacts(json_store, output_dir=tmp_path)

        assert orphan_id in result["package_ids"]
        assert not result["errors"]
        assert existing_report.exists()
        assert not orphan_report.exists()
        assert not status_file.exists()
        assert unrelated.exists()

    def test_work_package_auto_prunes_to_limit(self, json_store: JsonStore):
        ids = []
        for day in range(1, 22):
            saved = json_store.save_work_package({
                "reg": "B-LIM",
                "description": "上限测试",
                "date": f"2026.01.{day:02d}",
                "all_items": [],
            })
            ids.append(saved["package_id"])

        packages = [wp for wp in json_store.get_work_packages() if wp.get("reg") == "B-LIM"]
        assert len(packages) == 20
        remaining_ids = {wp["package_id"] for wp in packages}
        assert ids[0] not in remaining_ids
        assert ids[-1] in remaining_ids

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

    def test_work_package_limit_20(self, json_store: JsonStore):
        """工作包数量超过 20 个时自动删除最老包，保留最新 20 个。"""
        for i in range(22):
            json_store.save_work_package({
                "reg": f"B-{i:04d}",
                "description": f"包{i}",
                "date": f"2026.07.{i + 1:02d}",
            })
        wps = json_store.get_work_packages()
        assert len(wps) == 20

    def test_work_package_id_auto_generate(self, json_store: JsonStore):
        """未提供package_id时自动生成UUID"""
        data = json_store.save_work_package({"reg": "B-1234", "description": "测试", "date": "2026.07.22"})
        assert len(data["package_id"]) > 0


def _limit_pkg(reg, desc, date, codes=()):
    return {"reg": reg, "description": desc, "date": date,
            "all_items": [{"task_code": c} for c in codes]}


class TestWorkPackageLimitExplicit:
    def test_over_limit_old_dated_incoming_replaces_oldest_existing(self, json_store: JsonStore):
        """补传旧日期包也作为新导入保留；为给新包腾位，删除最老的已有包。"""
        for i in range(20):
            json_store.save_work_package(_limit_pkg(f"B-{i}", "X", f"2026-12-{i + 1:02d}"))
        assert len(json_store.get_work_packages()) == 20

        saved = json_store.save_work_package(_limit_pkg("B-OLD", "OLD", "2026-01-01"))

        assert json_store.get_work_package(saved["package_id"]) is not None
        packages = json_store.get_work_packages()
        assert len(packages) == 20
        assert any(w["reg"] == "B-OLD" for w in packages)
        assert not any(w["reg"] == "B-0" for w in packages)

    def test_over_limit_newest_still_saved(self, json_store: JsonStore):
        """日期最新的包可正常保存，并淘汰最旧的一个。"""
        for i in range(20):
            json_store.save_work_package(_limit_pkg(f"B-{i}", "X", f"2026-01-{10 + i:02d}"))
        saved = json_store.save_work_package(_limit_pkg("B-NEW", "NEW", "2027-01-01"))

        assert json_store.get_work_package(saved["package_id"]) is not None
        packages = json_store.get_work_packages()
        assert len(packages) == 20
        assert not any(w["reg"] == "B-0" for w in packages)

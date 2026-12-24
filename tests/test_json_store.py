"""JsonStore 单元测试"""
import json
import os
import shutil
from pathlib import Path

import pytest

from reqman.models.json_store import JsonStore, JsonStoreCorruptionError


class TestInit:
    def test_init_creates_file(self, json_store: JsonStore, tmp_db_path: str):
        assert os.path.exists(tmp_db_path)

    def test_init_contents(self, json_store: JsonStore):
        data = json_store._read()
        assert "cards" in data
        assert "card_sets" in data
        assert "aircraft" in data

    def test_double_init(self, tmp_db_path: str):
        JsonStore(tmp_db_path)
        JsonStore(tmp_db_path)


class TestAtomicWrite:
    def test_valid_json(self, json_store: JsonStore):
        data = json_store._read()
        assert isinstance(data, dict)
        assert "cards" in data

    def test_bak_file_restore(self, tmp_path: Path):
        db_path = str(tmp_path / "restore_test.json")
        store = JsonStore(db_path)
        store.add("BACKUP-TASK", "备份测试", "发动机", "A", "")
        shutil.copy2(db_path, db_path + ".bak")
        os.remove(db_path)
        store2 = JsonStore(db_path)
        codes = [c["task_code"] for c in store2.get_all()]
        assert "BACKUP-TASK" in codes


class TestCardCRUD:
    """注意: add() 返回 dict（含 id），get/delete/update 均接受 int id"""

    def test_add(self, json_store: JsonStore):
        r = json_store.add("CARD-001", "测试工卡", "发动机", "A", "")
        card = json_store.get(r["id"])
        assert card["task_code"] == "CARD-001"

    def test_get_not_found(self, json_store: JsonStore):
        assert json_store.get(999) is None

    def test_update(self, json_store: JsonStore):
        r = json_store.add("CARD-001", "旧名称", "发动机", "A", "")
        json_store.update(r["id"], task_name="新名称")
        assert json_store.get(r["id"])["task_name"] == "新名称"

    def test_delete(self, json_store: JsonStore):
        r = json_store.add("CARD-001", "待删除", "发动机", "A", "")
        assert json_store.delete(r["id"]) is True
        assert json_store.get(r["id"]) is None

    def test_delete_not_found(self, json_store: JsonStore):
        assert json_store.delete(999) is False

    def test_get_all(self, json_store: JsonStore):
        json_store.add("CARD-001", "工卡1", "发动机", "A", "")
        json_store.add("CARD-002", "工卡2", "电子", "B", "")
        assert len(json_store.get_all()) == 2

    def test_get_all_with_search(self, json_store: JsonStore):
        json_store.add("ENG-001", "发动机检查", "发动机", "A", "")
        json_store.add("ELE-001", "电子检查", "电子", "B", "")
        assert len(json_store.get_all(search="发动机")) == 1

    def test_get_all_with_category(self, json_store: JsonStore):
        json_store.add("ENG-001", "发动机检查", "发动机", "A", "")
        json_store.add("ELE-001", "电子检查", "电子", "B", "")
        assert len(json_store.get_all(category="电子")) == 1

    def test_find_by_code(self, json_store: JsonStore):
        json_store.add("UNIQUE-001", "编码测试", "发动机", "A", "")
        card = json_store.find_by_code("UNIQUE-001")
        assert card is not None and card["task_code"] == "UNIQUE-001"

    def test_find_by_code_not_found(self, json_store: JsonStore):
        assert json_store.find_by_code("NON-EXIST") is None

    def test_find_by_codes_batch(self, json_store: JsonStore):
        json_store.add("BC-001", "批量1", "发动机", "A", "")
        json_store.add("BC-002", "批量2", "发动机", "A", "")
        result = json_store.find_by_codes(["BC-001", "BC-002", "MISSING"])
        assert set(result.keys()) == {"BC-001", "BC-002"}
        assert result["BC-001"]["task_name"] == "批量1"

    def test_find_by_codes_empty_and_dedup(self, json_store: JsonStore):
        json_store.add("BC-003", "批量3", "发动机", "A", "")
        assert json_store.find_by_codes([]) == {}
        result = json_store.find_by_codes(["BC-003", "BC-003 "])
        assert list(result.keys()) == ["BC-003"]

    def test_duplicate_code_returns_none(self, json_store: JsonStore):
        json_store.add("DUP-001", "工卡1", "发动机", "A", "")
        r2 = json_store.add("DUP-001", "工卡2", "发动机", "A", "")
        assert r2 is None


class TestCardSetCRUD:
    def test_add_set(self, json_store: JsonStore):
        r = json_store.add_set(name="测试组", description="测试用", category="发动机")
        s = json_store.get_set(r["id"])
        assert s["name"] == "测试组"

    def test_get_set_not_found(self, json_store: JsonStore):
        assert json_store.get_set(999) is None

    def test_update_set(self, json_store: JsonStore):
        r = json_store.add_set(name="旧名称", description="测试", category="发���机")
        json_store.update_set(r["id"], name="新名称")
        assert json_store.get_set(r["id"])["name"] == "新名称"

    def test_delete_set(self, json_store: JsonStore):
        r = json_store.add_set(name="待删除", description="测试", category="发动机")
        assert json_store.delete_set(r["id"]) is True
        assert json_store.get_set(r["id"]) is None

    def test_delete_set_not_found(self, json_store: JsonStore):
        assert json_store.delete_set(999) is False

    def test_get_all_sets(self, json_store: JsonStore):
        json_store.add_set(name="组A", description="", category="发动机")
        json_store.add_set(name="组B", description="", category="电子")
        assert len(json_store.get_all_sets()) == 2

    def test_get_cards_in_set(self, json_store: JsonStore):
        r_set = json_store.add_set(name="测试组", description="", category="发动机")
        c1 = json_store.add("CARD-001", "工卡1", "发动机", "A", "")
        c2 = json_store.add("CARD-002", "工卡2", "发动机", "A", "")
        json_store.update(c1["id"], set_id=r_set["id"])
        json_store.update(c2["id"], set_id=r_set["id"])
        assert len(json_store.get_cards_in_set(r_set["id"])) == 2


class TestAircraftCRUD:
    def test_add_aircraft(self, json_store: JsonStore):
        r = json_store.add_aircraft(reg="B-1234", model="A320", engine="CFM56",
                                     fsn="1234", msn="5678", apu="APU-001")
        ac = json_store.get_aircraft(r["id"])
        assert ac["reg"] == "B-1234"
        assert ac["model"] == "A320"

    def test_get_aircraft_not_found(self, json_store: JsonStore):
        assert json_store.get_aircraft(999) is None

    def test_update_aircraft(self, json_store: JsonStore):
        r = json_store.add_aircraft(reg="B-1234", model="A320", engine="",
                                     fsn="", msn="", apu="")
        json_store.update_aircraft(r["id"], model="B737")
        assert json_store.get_aircraft(r["id"])["model"] == "B737"

    def test_delete_aircraft(self, json_store: JsonStore):
        r = json_store.add_aircraft(reg="B-1234", model="A320", engine="",
                                     fsn="", msn="", apu="")
        assert json_store.delete_aircraft(r["id"]) is True
        assert json_store.get_aircraft(r["id"]) is None

    def test_get_all_aircraft(self, json_store: JsonStore):
        json_store.add_aircraft(reg="B-1234", model="A320", engine="", fsn="", msn="", apu="")
        json_store.add_aircraft(reg="B-5678", model="B737", engine="", fsn="", msn="", apu="")
        assert len(json_store.get_all_aircraft()) == 2

    def test_find_aircraft_by_reg(self, json_store: JsonStore):
        json_store.add_aircraft(reg="B-1234", model="A320", engine="CFM56",
                                 fsn="", msn="", apu="")
        ac = json_store.find_aircraft_by_reg("B-1234")
        assert ac is not None and ac["model"] == "A320"

    def test_find_aircraft_by_reg_not_found(self, json_store: JsonStore):
        assert json_store.find_aircraft_by_reg("NON-EXIST") is None


class TestPersistence:
    def test_data_saved_to_disk(self, tmp_db_path: str):
        store = JsonStore(tmp_db_path)
        store.add("PERSIST-001", "持久性测试", "发动机", "A", "")
        del store
        store2 = JsonStore(tmp_db_path)
        codes = [c["task_code"] for c in store2.get_all()]
        assert "PERSIST-001" in codes

    def test_data_consistency(self, json_store: JsonStore):
        json_store.add("C-001", "工卡1", "发动机", "A", "")
        json_store.add("C-002", "工卡2", "电子", "B", "")
        json_store.delete(1)
        json_store.add_set(name="组1", description="", category="发动机")
        assert len(json_store.get_all()) == 1
        assert json_store.get_all()[0]["task_code"] == "C-002"
        assert len(json_store.get_all_sets()) == 1


class TestReminderFields:
    def test_card_defaults(self, json_store: JsonStore):
        card = json_store.add(task_code="R-001", task_name="提醒卡")
        assert card["card_ok"] is False
        assert card["reminder_confirmed"] is False
        assert card["reminder_type"] == ""

    def test_card_update_reminder_fields(self, json_store: JsonStore):
        card = json_store.add(task_code="R-002", task_name="卡")
        updated = json_store.update(card["id"], reminder_type="重点提醒", card_ok=True, reminder_confirmed=False)
        assert updated["reminder_type"] == "重点提醒"
        assert updated["card_ok"] is True
        assert updated["reminder_confirmed"] is False

    def test_card_add_with_reminder_type(self, json_store: JsonStore):
        card = json_store.add(task_code="R-003", task_name="卡", reminder_type="一般提醒")
        assert card["reminder_type"] == "一般提醒"

    def test_set_defaults_and_update(self, json_store: JsonStore):
        s = json_store.add_set(name="提醒组", description="", category="发动机")
        assert s["card_ok"] is False
        assert s["reminder_type"] == ""
        updated = json_store.update_set(s["id"], reminder_type="重点提醒", card_ok=True, reminder_confirmed=False)
        assert updated["reminder_type"] == "重点提醒"
        assert updated["card_ok"] is True


class TestSyncSetReminder:
    def test_sync_propagates_reminder_fields(self, json_store: JsonStore):
        card = json_store.add(task_code="S-001", task_name="卡")
        s = json_store.add_set(name="组A", description="", category="发动机",
                               reminder_type="重点提醒", card_ok=True, reminder_confirmed=False)
        json_store.update(card["id"], set_id=s["id"])
        json_store.sync_set_to_cards(s["id"])
        synced = json_store.get(card["id"])
        assert synced["reminder_type"] == "重点提醒"
        assert synced["card_ok"] is True
        assert synced["reminder_confirmed"] is False
        assert synced["category"] == "发动机"


class TestNextIdHeal:
    def test_next_id_lag_does_not_overwrite(self, tmp_path):
        """next_id 落后于现存实体时，新增不得覆盖现有实体（服务器数据实证：1032 vs 1036）"""
        db_path = str(tmp_path / "lag.json")
        Path(db_path).write_text(json.dumps({
            "next_id": 1032,
            "cards": {str(i): {"id": i, "task_code": f"C-{i}"} for i in range(1028, 1033)},
            "card_sets": {str(i): {"id": i, "name": f"S-{i}"} for i in range(1033, 1037)},
            "aircraft": {},
        }), encoding="utf-8")
        store = JsonStore(db_path)
        r = store.add("NEW-001", "新卡", "机体", "", "")
        assert r["id"] == 1037
        # 现有实体原样保留
        assert store.get(1032)["task_code"] == "C-1032"
        assert store.get_set(1036)["name"] == "S-1036"


class TestIndexHeal:
    def test_dirty_index_heals_on_read(self, tmp_path):
        """悬挂索引（指向 task_code 不匹配的卡）读取即自愈（服务器数据实证）"""
        db_path = str(tmp_path / "dirty.json")
        Path(db_path).write_text(json.dumps({
            "next_id": 2,
            "cards": {"1": {"id": 1, "task_code": "REAL-CODE"}},
            "code_index": {"GHOST-CODE": 1, "REAL-CODE": 1},
        }), encoding="utf-8")
        store = JsonStore(db_path)
        assert store.find_by_code("GHOST-CODE") is None
        assert store.find_by_code("REAL-CODE")["id"] == 1
        store.update(1, task_name="触发写入")  # 写后索引自愈持久化
        runtime_after = json.loads(Path(str(tmp_path / "dirty_runtime.json")).read_text(encoding="utf-8"))
        assert "GHOST-CODE" not in runtime_after.get("code_index", {})

    def test_index_missing_rebuilt(self, tmp_path):
        db_path = str(tmp_path / "noidx.json")
        Path(db_path).write_text(json.dumps({"cards": {"1": {"id": 1, "task_code": "C-001"}}}), encoding="utf-8")
        store = JsonStore(db_path)
        assert store.find_by_code("C-001")["id"] == 1


class TestCancelledMarkRestore:
    def test_restore_requires_cancelled_card(self, json_store):
        """restore 只接受已作废卡；在用卡/不存在卡一律 ValueError"""
        live = json_store.add("LIVE-1", "在用卡", "机体", "", "")
        with pytest.raises(ValueError):
            json_store.restore_cancelled(live["id"])
        with pytest.raises(ValueError):
            json_store.restore_cancelled(99999)
        assert json_store.get(live["id"])["cancelled"] is False  # 未被误动

    def test_restore_keeps_id_and_tools(self, json_store):
        """恢复：同 id、数据原样、写 restore 日志"""
        card = json_store.add("RC-1", "恢复卡", "机体", "", "")
        json_store.update(card["id"], tools=[{"device_name": "扳手", "part_number": "",
                                              "quantity": "1", "remark": "", "usage_type": "借用"}])
        json_store.mark_cancelled(card["id"], source="full_version", set_name="")
        restored = json_store.restore_cancelled(card["id"])
        assert restored["id"] == card["id"]
        assert restored["cancelled"] is False
        assert restored["tools"][0]["device_name"] == "扳手"
        assert restored["tools"][0]["device_name"] == "扳手"
        assert any(l["operation"] == "restore" for l in json_store.get_logs())

    def test_bulk_mark_cancelled_single_write(self, json_store):
        """批量作废：单次落盘标记全部，每张留 cancel 日志，跳过已作废/不存在"""
        a = json_store.add("BK-1", "批1", "机体", "", "")
        b = json_store.add("BK-2", "批2", "机体", "", "")
        c = json_store.add("BK-3", "批3", "机体", "", "")
        json_store.mark_cancelled(c["id"], source="full_version", set_name="")
        writes = []
        real_write = json_store._write

        def counting_write(data):
            writes.append(1)
            return real_write(data)

        json_store._write = counting_write
        try:
            marked = json_store.bulk_mark_cancelled(
                [a["id"], b["id"], c["id"], 99999], source="package_version")
        finally:
            json_store._write = real_write
        assert [m["task_code"] for m in marked] == ["BK-1", "BK-2"]  # 跳过已作废 BK-3 与幽灵 id
        assert len(writes) == 1                                        # 单次落盘
        for code in ("BK-1", "BK-2"):
            card = json_store.find_by_code(code)
            assert card["cancelled"] is True
            assert card["cancel_source"] == "package_version"
        logs = [l for l in json_store.get_logs()
                if l["operation"] == "cancel" and l["target_identifier"] in ("BK-1", "BK-2")]
        assert len(logs) == 2                                           # 审计等价


class TestAtomicWriteFailure:
    def test_write_failure_keeps_target(self, json_store, monkeypatch):
        """os.replace 失败时目标文件必须原样保留且抛异常（而非被截断覆盖）"""
        import reqman.models.json_store as jsm

        json_store.add("SAFE-001", "卡", "发动机", "A", "")
        good = json.loads(Path(json_store._path).read_text(encoding="utf-8"))

        def boom(src, dst):
            raise OSError("simulated replace failure")

        monkeypatch.setattr(jsm.os, "replace", boom)
        with pytest.raises(OSError):
            json_store.add("SAFE-002", "卡2", "发动机", "A", "")
        monkeypatch.undo()
        after = json.loads(Path(json_store._path).read_text(encoding="utf-8"))
        assert after["cards"] == good["cards"]  # 好文件未被截断/覆盖


class TestWriteConsistency:
    def test_save_work_package_threaded_no_loss(self, tmp_path):
        """多线程并发保存工作包不得互相丢失（save_work_package 曾是唯一无锁的读改写）"""
        import threading

        store = JsonStore(str(tmp_path / "wp.json"))

        def save(i):
            store.save_work_package({"reg": f"B-{i:04d}", "description": "d", "date": "2026.08.28"})

        ts = [threading.Thread(target=save, args=(i,)) for i in range(10)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        assert len(store.get_work_packages()) == 10

    def test_update_duplicate_code_rejected(self, json_store):
        """编辑工卡号不得占用其他卡已有的工卡号（脏索引的产生源头）"""
        a = json_store.add("CODE-A", "卡A", "机体", "", "")
        b = json_store.add("CODE-B", "卡B", "机体", "", "")
        with pytest.raises(ValueError):
            json_store.update(b["id"], task_code="CODE-A")
        # 拒绝且无副作用
        assert json_store.get(b["id"])["task_code"] == "CODE-B"
        assert json_store.get(a["id"])["task_code"] == "CODE-A"
        assert json_store.find_by_code("CODE-A")["id"] == a["id"]


class TestCorruptRefuseWrite:
    def test_corrupt_runtime_refuses_write(self, json_store):
        """运行时文件损坏后拒绝一切写入，防止残缺库被合法化持久化"""
        json_store.add("CORR-001", "卡", "机体", "", "")
        Path(json_store._runtime_path).write_text("{corrupted", encoding="utf-8")
        with pytest.raises(RuntimeError):
            json_store.add("CORR-002", "卡2", "机体", "", "")
        # 核心文件未被"半张库"覆盖
        core = json.loads(Path(json_store._path).read_text(encoding="utf-8"))
        assert "CORR-002" not in [c["task_code"] for c in core["cards"].values()]
        assert "CORR-001" in [c["task_code"] for c in core["cards"].values()]


class TestCorruptionSafety:
    @pytest.mark.parametrize("bad_value", [[], None, "bad"])
    def test_invalid_json_root_is_rejected(self, tmp_path, bad_value):
        db_path = str(tmp_path / "invalid-root.json")
        Path(db_path).write_text(json.dumps(bad_value), encoding="utf-8")
        with pytest.raises(JsonStoreCorruptionError):
            JsonStore(db_path)

    def test_corrupt_runtime_without_backup_does_not_reset_core(self, tmp_path):
        db_path = str(tmp_path / "protected.json")
        store = JsonStore(db_path)
        store.add("KEEP-001", "保留卡", "机体", "", "")
        runtime_path = str(tmp_path / "protected_runtime.json")
        os.remove(runtime_path + ".bak")
        Path(runtime_path).write_text("{corrupt", encoding="utf-8")
        with pytest.raises(JsonStoreCorruptionError):
            JsonStore(db_path)
        assert "KEEP-001" in Path(db_path).read_text(encoding="utf-8")

    def test_legacy_defaults_are_not_shared(self, tmp_path):
        db_path = str(tmp_path / "legacy.json")
        Path(db_path).write_text(json.dumps({"cards": {"1": {"id": 1, "task_code": "LEGACY"}}}), encoding="utf-8")
        store = JsonStore(db_path)
        first = store.get(1)
        first["tools"].append({"device_name": "临时"})
        second = store.get(1)
        assert second["tools"] == []

    def test_get_all_missing_key_safe(self, tmp_path):
        """数据缺 task_code 键时 get_all 不得 500（KeyError 防护）"""
        db_path = str(tmp_path / "missing.json")
        Path(db_path).write_text(json.dumps({"cards": {"1": {"id": 1}}}), encoding="utf-8")  # 缺 task_code
        store = JsonStore(db_path)
        cards = store.get_all()
        assert len(cards) == 1 and cards[0]["id"] == 1
        assert len(store.get_all(search="任意")) == 0

    def test_non_numeric_card_key_does_not_crash(self, tmp_path):
        """手工编辑产生非数字卡主键：读取/写索引跳过并告警，不再 ValueError 致启动失败"""
        db_path = str(tmp_path / "badkey.json")
        Path(db_path).write_text(json.dumps({
            "cards": {"1": {"id": 1, "task_code": "OK-1"},
                      "x9": {"id": 9, "task_code": "BAD-9"}},
            "code_index": {"OK-1": 1},
        }), encoding="utf-8")
        store = JsonStore(db_path)
        assert store.find_by_code("OK-1")["id"] == 1
        assert store.find_by_code("BAD-9") is None   # 非数字键的卡不进索引
        result = store.add("NEW-1", "新卡", "机体", "", "")   # 写路径索引校验不抛
        assert result["id"] == 2

    def test_aircraft_reg_dup_and_required(self, json_store):
        """机号必填且不得重复（find_aircraft_by_reg 依赖唯一性）"""
        from reqman.services.card_service import CardService, ServiceError

        svc = CardService(json_store)
        svc.add_aircraft(reg="B-1111", model="A320")
        with pytest.raises(ServiceError):
            svc.add_aircraft(reg="B-1111", model="B737")  # 重复
        with pytest.raises(ServiceError):
            svc.add_aircraft(reg="   ", model="A320")  # 空
        ac = svc.get_aircraft(1)
        with pytest.raises(ServiceError):
            svc.update_aircraft(ac["id"], reg="")  # 编辑清空
        svc.add_aircraft(reg="B-2222", model="A320")
        with pytest.raises(ServiceError):
            svc.update_aircraft(ac["id"], reg="B-2222")  # 编辑撞已有机号
        assert svc.get_aircraft(ac["id"])["reg"] == "B-1111"


class TestLogAutoTrim:
    def test_add_log_auto_trims_to_limit(self, json_store):
        """每次新增日志自动清理：仅保留最新 MAX_LOGS 条（本地/服务器同一行为）"""
        from reqman.models.json_store.core import MAX_LOGS

        db = json_store._read()
        total = MAX_LOGS + 5
        for i in range(total):
            json_store._add_log(db, "add", "card", i, f"C-{i}", "", [])
        json_store._write(db)
        logs = json_store.get_logs(limit=MAX_LOGS)
        assert len(logs) == MAX_LOGS
        ids = {l["id"] for l in logs}
        assert total in ids  # 最新保留
        assert 1 not in ids and 5 not in ids  # 最旧丢弃


class TestAmroRuntime:
    """v3.5.0 T3：卡版本字段 + 同步状态键 + 版本日志筛选"""

    def test_card_write_date_backcompat(self, json_store):
        """write_date 字段 _norm 自动补默认，旧数据零迁移"""
        r = json_store.add("NEW-100", "卡", "机体", "", "")
        assert r["write_date"] == ""
        got = json_store.get(r["id"])
        assert got["write_date"] == ""

    def test_update_write_date_changes_logged(self, json_store):
        """update 支持 write_date 且产生版本日志所需的 changes 条目"""
        r = json_store.add("WD-1", "卡", "机体", "", "")
        json_store.update(r["id"], write_date="2026-08-01 09:00:00")
        logs = json_store.get_logs()
        assert any(c["field"] == "write_date" for l in logs for c in l["changes"])

    def test_version_logs_filters_card_logs(self, json_store):
        """版本日志=card_logs 中 changes 含 write_date 的条目（无新存储）"""
        r = json_store.add("C-1", "卡", "机体", "", "")
        json_store.update(r["id"], task_name="改名")          # 非版本日志
        json_store.update(r["id"], write_date="2026-08-01 09:00:00")  # 版本日志
        logs = json_store.get_version_logs()
        assert len(logs) == 1 and logs[0]["target_identifier"] == "C-1"


class TestBulkUpdateLogSemantics:
    """bulk_update log/touch 语义：自动批量刷新不写日志、不刷"新建/编辑时间"。"""

    def test_log_false_touch_false_updates_fields_only(self, json_store: JsonStore):
        card = json_store.add("BU-001", "卡", "机体", "", "")
        log_time_before = json_store.get(card["id"])["log_time"]
        logs_before = len(json_store._read()["card_logs"])

        json_store.bulk_update({card["id"]: {"write_date": "2026-09-01 08:00:00"}},
                               log=False, touch=False)

        updated = json_store.get(card["id"])
        assert updated["write_date"] == "2026-09-01 08:00:00"
        assert updated["log_time"] == log_time_before          # 自动行为不冒充人工编辑
        assert len(json_store._read()["card_logs"]) == logs_before  # 无新日志

    def test_default_behaviour_unchanged(self, json_store: JsonStore):
        """默认 log=True, touch=True：行为与旧版一致（写日志+刷时间）。"""
        card = json_store.add("BU-002", "卡", "机体", "", "")
        logs_before = len(json_store._read()["card_logs"])

        json_store.bulk_update({card["id"]: {"write_date": "2026-09-02 08:00:00"}})

        updated = json_store.get(card["id"])
        assert updated["write_date"] == "2026-09-02 08:00:00"
        assert updated["log_time"] != ""   # 已刷新为今天
        assert len(json_store._read()["card_logs"]) == logs_before + 1

    def test_touch_false_keeps_code_index_maintenance(self, json_store: JsonStore):
        """touch=False 时工卡号索引维护照常执行（静默不改索引行为）。"""
        card = json_store.add("BU-003", "卡", "机体", "", "")
        json_store.bulk_update({card["id"]: {"task_code": "BU-003-NEW"}},
                               log=False, touch=False)
        assert json_store.get(card["id"])["task_code"] == "BU-003-NEW"
        assert json_store._read()["code_index"]["BU-003-NEW"] == card["id"]
        assert "BU-003" not in json_store._read()["code_index"]


class TestSyncSetToCardsLog:
    """sync_set_to_cards 属人工链：成员卡刷时间 + 1 条汇总日志；N=0 跳过。"""

    def test_sync_writes_one_summary_log_and_touches_members(self, json_store: JsonStore):
        c1 = json_store.add("SL-001", "同步卡1", "发动机", "A", "")
        c2 = json_store.add("SL-002", "同步卡2", "发动机", "A", "")
        s = json_store.add_set(name="汇总日志组", description="", category="发动机")
        json_store.update(c1["id"], set_id=s["id"])
        json_store.update(c2["id"], set_id=s["id"])
        member_logs_before = len(json_store._read()["card_logs"])
        old_times = {json_store.get(c["id"])["log_time"] for c in (c1, c2)}

        json_store.sync_set_to_cards(s["id"])

        logs = json_store._read()["card_logs"]
        assert len(logs) == member_logs_before + 1   # 恰 1 条汇总日志
        summary = logs[-1]
        assert summary["operation"] == "update" and summary["target_type"] == "card"
        assert "工卡组同步" in summary["target_identifier"]
        assert summary["target_identifier"].startswith("SL-")
        assert any(ch["field"] == "category" for ch in summary["changes"])  # changes 摘要可考证
        for c in (c1, c2):
            assert json_store.get(c["id"])["log_time"] not in (None, "") and \
                json_store.get(c["id"])["log_time"] >= min(old_times)

    def test_sync_empty_set_skips_log_and_touch(self, json_store: JsonStore):
        """N=0（组内无卡）：不刷时间、不写汇总日志。"""
        s = json_store.add_set(name="空组", description="", category="机体")
        logs_before = len(json_store._read()["card_logs"])

        json_store.sync_set_to_cards(s["id"])

        assert len(json_store._read()["card_logs"]) == logs_before

    def test_sync_skips_cancelled_members(self, json_store: JsonStore):
        """作废成员冻结：同步不覆盖其字段、不刷 log_time、不计入汇总条数。"""
        alive = json_store.add("SL-100", "在用成员", "发动机", "A", "")
        dead = json_store.add("SL-101", "作废成员", "发动机", "A", "")
        s = json_store.add_set(name="含作废成员组", description="", category="特检")
        json_store.update_set(s["id"], tools=[{"device_name": "组工具"}])
        json_store.update(alive["id"], set_id=s["id"])
        json_store.update(dead["id"], set_id=s["id"],
                          tools=[{"device_name": "冻结现场工具"}])
        json_store.mark_cancelled(dead["id"], source="full_version", set_name="")
        dead_before = json_store.get(dead["id"])

        json_store.sync_set_to_cards(s["id"])

        alive_after = json_store.get(alive["id"])
        dead_after = json_store.get(dead["id"])
        assert alive_after["category"] == "特检"                       # 在用成员照常同步
        assert alive_after["tools"][0]["device_name"] == "组工具"
        assert dead_after["category"] == "发动机"                      # 作废成员原样冻结
        assert dead_after["tools"][0]["device_name"] == "冻结现场工具"
        assert dead_after["log_time"] == dead_before["log_time"]
        summary = json_store._read()["card_logs"][-1]
        assert "等1张" in summary["target_identifier"]                 # 只计在用 1 张


def test_revision_fields_default_and_updates(json_store):
    """改版原因/修订内容：默认空串；update / bulk_update 可写；旧记录读取自动补默认。"""
    card = json_store.add("RV-001", "改版卡", "电子")
    got = json_store.find_by_code("RV-001")
    assert got["revision_reason"] == "" and got["revision_content"] == ""

    json_store.update(card["id"], revision_reason="手册升版", revision_content="修订步骤A")
    got = json_store.find_by_code("RV-001")
    assert got["revision_reason"] == "手册升版" and got["revision_content"] == "修订步骤A"

    json_store.bulk_update({card["id"]: {"revision_reason": "EO改版", "revision_content": "优化步骤"}},
                           log=False, touch=False)
    got = json_store.find_by_code("RV-001")
    assert got["revision_reason"] == "EO改版" and got["revision_content"] == "优化步骤"
    assert got["write_date"] == ""   # 不改动其他字段

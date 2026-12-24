"""日志功能测试"""
from reqman.models.json_store import JsonStore


class TestCardLogs:
    def test_add_log(self, json_store: JsonStore):
        """添加工卡日志"""
        json_store.add("CARD-001", "测试工卡", "发动机", "A", "")
        logs = json_store.get_logs()
        assert len(logs) >= 1
        # 最新日志排在最前面
        assert logs[0]["operation"] == "add"
        assert logs[0]["target_type"] == "card"

    def test_add_log_id_auto_increment(self, json_store: JsonStore):
        """日志ID自增"""
        json_store.add("CARD-001", "工卡1", "发动机", "A", "")
        json_store.add("CARD-002", "工卡2", "发动机", "A", "")
        logs = json_store.get_logs()
        ids = [l["id"] for l in logs]
        # get_logs 按时间降序返回，所以最新日志在前、ID更大
        assert ids == sorted(ids, reverse=True)
        assert len(set(ids)) == len(ids)  # 无重复ID

    def test_update_log(self, json_store: JsonStore):
        """更新工卡产生日志"""
        r = json_store.add("CARD-001", "旧名称", "发动机", "A", "")
        json_store.update(r["id"], task_name="新名称")
        logs = json_store.get_logs(operation="update")
        assert len(logs) >= 1

    def test_revision_event_writes_revise_log(self, json_store: JsonStore):
        """AMRO 改版事件在批量更新事务中写为 revise 日志，不产生普通 update 日志。"""
        card = json_store.add("CSC-REV-001", "改版测试", "发动机", "A", "")
        event = {
            "card_id": card["id"],
            "task_code": "CSC-REV-001",
            "task_name": "改版测试",
            "old_wd": "2025-01-01",
            "new_wd": "2026-12-20",
            "old_revision_reason": "旧原因",
            "revision_reason": "新原因",
            "old_revision_content": "旧内容",
            "revision_content": "新内容",
        }

        json_store.bulk_update(
            {card["id"]: {
                "write_date": "2026-12-20",
                "revision_reason": "新原因",
                "revision_content": "新内容",
            }},
            log=False,
            touch=False,
            revision_events=[event],
        )

        logs = json_store.get_logs(operation="revise")
        assert len(logs) == 1
        log = logs[0]
        assert log["target_type"] == "card"
        assert log["target_identifier"] == "CSC-REV-001"
        fields = {change["field"]: change for change in log["changes"]}
        assert fields["write_date"]["old"] == "2025-01-01"
        assert fields["write_date"]["new"] == "2026-12-20"
        assert fields["revision_reason"]["old"] == "旧原因"
        assert fields["revision_reason"]["new"] == "新原因"
        assert fields["revision_content"]["old"] == "旧内容"
        assert fields["revision_content"]["new"] == "新内容"
        assert json_store.get_logs(operation="update") == []

    def test_delete_log(self, json_store: JsonStore):
        """删除工卡产生日志"""
        r = json_store.add("CARD-001", "待删除", "发动机", "A", "")
        json_store.delete(r["id"])
        logs = json_store.get_logs(operation="delete")
        assert len(logs) >= 1

    def test_get_logs_filter_operation(self, json_store: JsonStore):
        """按操作类型筛选"""
        json_store.add("CARD-001", "工卡1", "发动机", "A", "")
        r = json_store.add("CARD-002", "工卡2", "发动机", "A", "")
        json_store.update(r["id"], task_name="新名称")
        add_logs = json_store.get_logs(operation="add")
        update_logs = json_store.get_logs(operation="update")
        assert len(add_logs) >= 2
        assert len(update_logs) >= 1

    def test_get_logs_filter_target_type(self, json_store: JsonStore):
        """按目标类型筛选"""
        json_store.add("CARD-001", "工卡1", "发动机", "A", "")
        json_store.add_set(name="测试组", description="", category="发动机")
        card_logs = json_store.get_logs(target_type="card")
        set_logs = json_store.get_logs(target_type="set")
        assert len(card_logs) >= 1
        assert len(set_logs) >= 1

    def test_get_logs_limit(self, json_store: JsonStore):
        """limit参数限制返回数量"""
        for i in range(5):
            json_store.add(f"CARD-{i:03d}", f"工卡{i}", "发动机", "A", "")
        logs = json_store.get_logs(limit=3)
        assert len(logs) == 3

    def test_delete_logs(self, json_store: JsonStore):
        """删除指定日志"""
        json_store.add("CARD-001", "工卡1", "发动机", "A", "")
        logs = json_store.get_logs()
        log_ids = [l["id"] for l in logs]
        deleted = json_store.delete_logs(log_ids[:1])
        assert deleted >= 1

    def test_delete_logs_not_found(self, json_store: JsonStore):
        """删除不存在的日志返回0"""
        deleted = json_store.delete_logs([99999])
        assert deleted == 0

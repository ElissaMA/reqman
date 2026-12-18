"""工卡管理 API 集成测试"""



class TestListCards:
    """工卡列表接口测试"""

    def test_list_empty(self, client):
        """空数据库返回空列表页面"""
        resp = client.get("/card/list")
        assert resp.status_code == 200

    def test_list_with_data(self, prefilled_client):
        """预填充后返回工卡列表页面"""
        resp = prefilled_client.get("/card/list")
        assert resp.status_code == 200

    def test_list_all_cards_json(self, prefilled_client):
        """工卡选择器列表端点"""
        resp = prefilled_client.get("/card/list-json")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["success"] is True
        assert len(data["data"]) == 5

    def test_list_search_by_code(self, prefilled_client):
        """按工卡号搜索"""
        resp = prefilled_client.get("/card/list?search=ENG")
        assert resp.status_code == 200

    def test_list_search_by_name(self, prefilled_client):
        """按工卡名搜索"""
        resp = prefilled_client.get("/card/list?search=蒙皮")
        assert resp.status_code == 200

    def test_list_filter_category(self, prefilled_client):
        """按专业分类筛选"""
        resp = prefilled_client.get("/card/list?category=电子")
        assert resp.status_code == 200

    def test_list_filter_nonexistent_category(self, prefilled_client):
        """不存在的分类返回空"""
        resp = prefilled_client.get("/card/list?category=不存在")
        assert resp.status_code == 200


class TestCardDetail:
    """工卡详情接口测试"""

    def test_revision_fields_exposed_in_detail(self, prefilled_client, store):
        """改版原因/修订内容随 /card/<id> 返回；未同步过的卡默认空串。"""
        card = store.find_by_code("ENG-001")
        store.update(card["id"], revision_reason="手册升版", revision_content="修订步骤A")
        data = prefilled_client.get(f"/card/{card['id']}").get_json()["data"]
        assert data["revision_reason"] == "手册升版"
        assert data["revision_content"] == "修订步骤A"

        other = store.find_by_code("ENG-002")
        d2 = prefilled_client.get(f"/card/{other['id']}").get_json()["data"]
        assert d2["revision_reason"] == "" and d2["revision_content"] == ""

    def test_revision_fields_survive_other_field_update(self, prefilled_client, store):
        """普通编辑/批量更新其它字段不得清掉改版原因/修订内容。"""
        card = store.find_by_code("ENG-001")
        store.update(card["id"], revision_reason="手册升版", revision_content="修订步骤A")
        store.bulk_update({card["id"]: {"write_date": "2026-08-01"}}, log=False, touch=False)
        data = prefilled_client.get(f"/card/{card['id']}").get_json()["data"]
        assert data["write_date"] == "2026-08-01"
        assert data["revision_reason"] == "手册升版"
        assert data["revision_content"] == "修订步骤A"

    def test_reference_search_by_code_and_name(self, prefilled_client):
        for query in ("ENG-001", "发动机检查"):
            resp = prefilled_client.get(f"/card/reference-search?q={query}")
            assert resp.status_code == 200
            payload = resp.get_json()
            assert payload["success"] is True
            assert any(row["task_code"] == "ENG-001" for row in payload["data"])
            assert all("tools" not in row and "materials" not in row for row in payload["data"])

    def test_reference_search_excludes_current_card(self, prefilled_client):
        resp = prefilled_client.get("/card/reference-search?q=ENG&exclude_id=1")
        assert resp.status_code == 200
        assert all(row["id"] != 1 for row in resp.get_json()["data"])

    def test_reference_search_reports_three_counts(self, prefilled_client):
        """结果项需带三类数量，供选择列表展示（manuals_count 为本次新增）。"""
        payload = prefilled_client.get("/card/reference-search?q=ENG-001").get_json()
        row = next(r for r in payload["data"] if r["task_code"] == "ENG-001")
        for key in ("tools_count", "materials_count", "manuals_count"):
            assert isinstance(row[key], int), f"{key} 缺失或类型错误"
        detail = prefilled_client.get(f"/card/{row['id']}").get_json()["data"]
        assert row["manuals_count"] == len(detail.get("manuals") or [])

    def test_reference_search_requires_query(self, client):
        resp = client.get("/card/reference-search?q=")
        assert resp.status_code == 400

    def test_detail_existing(self, prefilled_client):
        """获取现有工卡详情"""
        resp = prefilled_client.get("/card/1")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["success"] is True
        card = data["data"]
        assert card["task_code"] == "ENG-001"
        assert card["category"] == "发动机"
        assert card["task_name"] == "发动机检查"

    def test_detail_not_found(self, prefilled_client):
        """不存在的工卡返回 404"""
        resp = prefilled_client.get("/card/9999")
        assert resp.status_code == 404

    def test_detail_with_set_info(self, prefilled_app, prefilled_client):
        """已加入工卡组的工卡，详情包含组信息"""
        svc = prefilled_app.extensions['card_service']
        sets = svc.list_card_sets()
        if sets:
            svc.update_card_set(sets[0]["id"], card_codes=["ENG-001"])
        resp = prefilled_client.get("/card/1")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["success"] is True
        assert data["data"].get("set_id") is not None


class TestCreateCard:
    """工卡新增接口测试"""

    CREATE_URL = "/card/new"

    def test_new_form_page(self, client):
        """新增工卡表单页面"""
        resp = client.get(self.CREATE_URL)
        assert resp.status_code == 200

    def test_create_ajax_success(self, prefilled_client, ajax_headers):
        """AJAX 创建工卡成功"""
        resp = prefilled_client.post(self.CREATE_URL, data={
            "task_code": "NEW-001",
            "task_name": "新建工卡",
            "category": "机体",
            "task_type": "A",
            "confirm_no_tools": "1",
            "confirm_no_mats": "1",
            "reminder_type": "一般提醒",
        }, headers=ajax_headers)
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["success"] is True

    def test_create_ajax_missing_code(self, prefilled_client, ajax_headers):
        """缺少工卡号时返回验证错误"""
        resp = prefilled_client.post(self.CREATE_URL, data={
            "task_name": "无编号工卡",
            "category": "机体",
            "task_type": "A",
            "confirm_no_tools": "1",
            "confirm_no_mats": "1",
        }, headers=ajax_headers)
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["success"] is False

    def test_create_ajax_duplicate_code(self, prefilled_client, ajax_headers):
        """重复工卡号返回验证错误"""
        resp = prefilled_client.post(self.CREATE_URL, data={
            "task_code": "ENG-001",
            "task_name": "重复工卡",
            "category": "发动机",
            "task_type": "A",
            "confirm_no_tools": "1",
            "confirm_no_mats": "1",
        }, headers=ajax_headers)
        data = resp.get_json()
        assert data["success"] is False

    def test_create_ajax_with_tools_mats(self, prefilled_client, ajax_headers):
        """创建工卡时同时添加工具和航材"""
        resp = prefilled_client.post(self.CREATE_URL, data={
            "task_code": "TM-001",
            "task_name": "工具航材工卡",
            "category": "电子",
            "task_type": "A",
            "tool_name[]": ["扳手", "螺丝刀"],
            "tool_pn[]": ["WR-001", "SD-001"],
            "tool_qty[]": ["1", "2"],
            "mat_name[]": ["润滑油", "密封胶"],
            "mat_pn[]": ["GRE-001", "SEAL-001"],
            "mat_qty[]": ["1瓶", "2支"],
            "reminder_type": "一般提醒",
        }, headers=ajax_headers)
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["success"] is True

    def test_create_form_redirect(self, prefilled_client):
        """表单提交（非 AJAX）重定向到列表页面"""
        resp = prefilled_client.post(self.CREATE_URL, data={
            "task_code": "FORM-001",
            "task_name": "表单提交工卡",
            "category": "机体",
            "task_type": "A",
            "confirm_no_tools": "1",
            "confirm_no_mats": "1",
            "reminder_type": "一般提醒",
        })
        assert resp.status_code in (302, 200)


class TestEditCard:
    """工卡编辑接口测试"""

    def _edit_url(self, card_id):
        return f"/card/{card_id}/edit"

    def test_edit_form_page(self, prefilled_client):
        """编辑表单页面"""
        resp = prefilled_client.get(self._edit_url(1))
        assert resp.status_code == 200

    def test_edit_ajax_success(self, prefilled_client, ajax_headers):
        """AJAX 编辑工卡成功"""
        resp = prefilled_client.post(self._edit_url(1), data={
            "task_name": "发动机检查(更新)",
            "category": "发动机",
            "task_type": "B",
            "confirm_no_tools": "1",
            "confirm_no_mats": "1",
            "reminder_type": "一般提醒",
        }, headers=ajax_headers)
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["success"] is True

    def test_edit_ajax_update_tools(self, prefilled_client, ajax_headers):
        """AJAX 编辑时更新工具航材"""
        resp = prefilled_client.post(self._edit_url(1), data={
            "task_name": "带工具的工卡",
            "category": "发动机",
            "tool_name[]": ["新工具"],
            "tool_pn[]": ["NT-001"],
            "tool_qty[]": ["1"],
            "mat_name[]": ["新航材"],
            "mat_pn[]": ["NM-001"],
            "mat_qty[]": ["1个"],
            "reminder_type": "重点提醒",
        }, headers=ajax_headers)
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["success"] is True

    def test_edit_not_found(self, prefilled_client, ajax_headers):
        """编辑不存在的工卡返回重定向"""
        resp = prefilled_client.post(self._edit_url(9999), data={
            "task_name": "不存在",
        }, headers=ajax_headers)
        assert resp.status_code == 302

    def test_edit_ajax_duplicate_code(self, prefilled_client, ajax_headers, store):
        """编辑工卡号撞其他卡已有编号时被拒绝，且双方数据不变"""
        resp = prefilled_client.post(self._edit_url(2), data={
            "task_code": "ENG-001",  # 卡1 已占用
            "task_name": "发动机拆装",
            "category": "发动机",
            "confirm_no_tools": "1",
            "confirm_no_mats": "1",
            "reminder_type": "一般提醒",
        }, headers=ajax_headers)
        data = resp.get_json()
        assert data["success"] is False
        assert "已存在" in data["message"]
        # 双方工卡号原样保留
        assert store.get(1)["task_code"] == "ENG-001"
        assert store.get(2)["task_code"] == "ENG-002"

    def test_edit_form_no_tools_no_mats(self, prefilled_client, ajax_headers):
        """编辑时确认无工具航材"""
        resp = prefilled_client.post(self._edit_url(1), data={
            "task_name": "无工具航材",
            "category": "发动机",
            "confirm_no_tools": "1",
            "confirm_no_mats": "1",
            "reminder_type": "一般提醒",
        }, headers=ajax_headers)
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["success"] is True


class TestDeleteCard:
    """工卡删除接口测试"""

    def _delete_url(self, card_id):
        return f"/card/{card_id}/delete"

    def test_delete_ajax_success(self, prefilled_client, ajax_headers):
        """AJAX 删除工卡成功"""
        resp = prefilled_client.post(self._delete_url(1),
                                      headers=ajax_headers)
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["success"] is True

    def test_delete_really_removed(self, prefilled_client, ajax_headers):
        """删除后工卡不再出现在列表中"""
        prefilled_client.post(self._delete_url(1), headers=ajax_headers)
        resp = prefilled_client.get("/card/1")
        assert resp.status_code == 404

    def test_delete_not_found(self, prefilled_client, ajax_headers):
        """删除不存在的工卡返回错误（AJAX 返回 200+success:false，非AJAX 返回 302）"""
        resp = prefilled_client.post(self._delete_url(9999),
                                      headers=ajax_headers)
        data = resp.get_json()
        assert data["success"] is False


class TestCardSetAPI:
    """工卡组管理接口测试"""

    SET_LIST_URL = "/card/sets"

    def test_list_sets(self, prefilled_client):
        """工卡组列表返回 HTML 页面"""
        resp = prefilled_client.get(self.SET_LIST_URL)
        assert resp.status_code == 200
        assert resp.content_type.startswith("text/html")

    def test_list_sets_empty(self, client):
        """空数据库返回空工卡组页面"""
        resp = client.get(self.SET_LIST_URL)
        assert resp.status_code == 200
        assert resp.content_type.startswith("text/html")

    def test_new_set_ajax(self, prefilled_client, ajax_headers):
        """AJAX 创建工卡组成功"""
        resp = prefilled_client.post("/card/sets/new", data={
            "name": "集成测试组",
            "description": "由集成测试创建",
            "category": "发动机",
            "card_codes[]": ["A320-TEST-001", "A320-TEST-002"],
            "confirm_no_tools": "1",
            "confirm_no_mats": "1",
            "reminder_type": "一般提醒",
        }, headers=ajax_headers)
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["success"] is True


class TestAircraftAPI:
    """飞机信息管理接口测试"""

    AIRCRAFT_URL = "/card/aircraft"

    def test_list_aircraft(self, prefilled_client):
        """飞机信息列表返回 HTML 页面"""
        resp = prefilled_client.get(self.AIRCRAFT_URL)
        assert resp.status_code == 200
        assert resp.content_type.startswith("text/html")

    def test_new_aircraft(self, prefilled_client):
        """新增飞机后列表页必须能看到（不只验证 302）。"""
        import uuid

        reg = f"B-9{uuid.uuid4().hex[:3].upper()}"
        resp = prefilled_client.post("/card/aircraft/new", data={
            "reg": reg, "model": "A330", "engine": "TRENT700",
            "fsn": "901", "msn": "09001", "apu": "GTCP331",
        })
        assert resp.status_code == 302
        html = prefilled_client.get("/card/aircraft").get_data(as_text=True)
        assert reg in html, "新增飞机未出现在列表页"
        assert "A330" in html

    def test_delete_aircraft(self, prefilled_client):
        """删除飞机后列表页不再出现该机号。"""
        import uuid

        reg = f"B-8{uuid.uuid4().hex[:3].upper()}"
        prefilled_client.post("/card/aircraft/new",
                               data={"reg": reg, "model": "B737", "engine": "CFM56"})
        svc = prefilled_client.application.extensions["card_service"]
        ac = next(a for a in svc.list_aircraft() if a["reg"] == reg)
        resp = prefilled_client.post(f"/card/aircraft/{ac['id']}/delete")
        assert resp.status_code == 302
        html = prefilled_client.get("/card/aircraft").get_data(as_text=True)
        assert reg not in html, "删除后机号仍在列表页"


class TestReminderResetApi:
    def test_reset_card_confirmation(self, client, store):
        # 先新增一张已确认卡（工具/航材/提醒三满足）
        resp = client.post("/card/new", data={
            "task_code": "R-200", "task_name": "卡", "category": "电子",
            "reminder_type": "一般提醒",
            "confirm_no_tools": "1", "confirm_no_mats": "1",
        }, headers={"X-Requested-With": "XMLHttpRequest"})
        assert resp.get_json()["success"] is True
        card = store.find_by_code("R-200")
        assert card["card_ok"] is True
        resp2 = client.post(f"/card/{card['id']}/reset-confirm",
                            headers={"X-Requested-With": "XMLHttpRequest"})
        assert resp2.get_json()["success"] is True
        assert store.find_by_code("R-200")["card_ok"] is False
        # 内容保留：提醒类型/工具确认未被清空
        assert store.find_by_code("R-200")["reminder_type"] == "一般提醒"


class TestConfirmSymmetry:
    """三块对称确认判定：有数据自动确认/无数据须勾选/提醒选类型即确认"""

    def _post(self, client, task_code="SYM-001", data=None):
        payload = {
            "task_code": task_code,
            "task_name": "对称确认卡",
            "category": "电子",
            "task_type": "A",
        }
        if data:
            payload.update(data)
        return client.post("/card/new", data=payload,
                           headers={"X-Requested-With": "XMLHttpRequest"})

    def test_all_missing_blocks_fail(self, client):
        """工具/航材/提醒均空且未勾选确认 → 校验失败"""
        resp = self._post(client)
        assert resp.get_json()["success"] is False

    def test_data_auto_confirms_three_blocks(self, client, store):
        """有工具/航材数据 + 选提醒类型 → 三块自动确认"""
        resp = self._post(client, task_code="SYM-002", data={
            "tool_name[]": ["扳手"], "tool_pn[]": ["WR-1"], "tool_qty[]": ["1"],
            "mat_name[]": ["润滑油"], "mat_pn[]": ["GRE-1"], "mat_qty[]": ["1瓶"],
            "reminder_type": "一般提醒",
        })
        assert resp.get_json()["success"] is True
        card = store.find_by_code("SYM-002")
        assert card["tools_confirmed"] is True
        assert card["materials_confirmed"] is True
        assert card["reminder_confirmed"] is True

    def test_reminder_type_alone_confirms(self, client, store):
        """选提醒类型即确认提醒（无需勾选确认无需提醒）"""
        resp = self._post(client, task_code="SYM-003", data={
            "confirm_no_tools": "1", "confirm_no_mats": "1",
            "reminder_type": "重点提醒",
        })
        assert resp.get_json()["success"] is True
        card = store.find_by_code("SYM-003")
        assert card["reminder_type"] == "重点提醒"
        assert card["reminder_confirmed"] is True

    def test_confirm_no_reminder_alone(self, client, store):
        """无提醒类型但勾选确认无需提醒 → 提醒确认"""
        resp = self._post(client, task_code="SYM-004", data={
            "confirm_no_tools": "1", "confirm_no_mats": "1",
            "confirm_no_reminder": "1",
        })
        assert resp.get_json()["success"] is True
        card = store.find_by_code("SYM-004")
        assert card["reminder_type"] == ""
        assert card["reminder_confirmed"] is True

    def test_reminder_missing_fails(self, client):
        """无提醒类型且未勾选确认无需提醒 → 校验失败"""
        resp = self._post(client, task_code="SYM-005", data={
            "confirm_no_tools": "1", "confirm_no_mats": "1",
        })
        assert resp.get_json()["success"] is False


class TestWriteDateApi:
    """编写日期（工卡版本日期）：新建/编辑全链路 + 清单列 + 操作日志标签"""

    def _post_new(self, client, task_code="WD-001", extra=None):
        payload = {
            "task_code": task_code, "task_name": "编写日期卡", "category": "电子",
            "confirm_no_tools": "1", "confirm_no_mats": "1",
            "reminder_type": "一般提醒",
        }
        if extra:
            payload.update(extra)
        return client.post("/card/new", data=payload,
                           headers={"X-Requested-With": "XMLHttpRequest"})

    def test_new_card_with_write_date(self, client, store):
        """新建工卡带编写日期 → 入库（YYYY-MM-DD）且清单页显示该列"""
        resp = self._post_new(client, extra={"write_date": "2026-08-05"})
        assert resp.get_json()["success"] is True
        card = store.find_by_code("WD-001")
        assert card["write_date"] == "2026-08-05"
        html = client.get("/card/list").get_data(as_text=True)
        assert "编写日期" in html and "2026-08-05" in html

    def test_new_card_write_date_blank(self, client, store):
        """留空 → 存空串（待 AMRO 同步）"""
        resp = self._post_new(client, task_code="WD-002")
        assert resp.get_json()["success"] is True
        assert store.find_by_code("WD-002")["write_date"] == ""

    def test_edit_card_write_date(self, client, store):
        """编辑工卡可改编写日期，清空则存空"""
        self._post_new(client, task_code="WD-003", extra={"write_date": "2026-08-01"})
        card = store.find_by_code("WD-003")
        resp = client.post(f"/card/{card['id']}/edit", data={
            "task_code": "WD-003", "task_name": "编写日期卡", "category": "电子",
            "confirm_no_tools": "1", "confirm_no_mats": "1",
            "reminder_type": "一般提醒", "write_date": "2026-08-10",
        }, headers={"X-Requested-With": "XMLHttpRequest"})
        assert resp.get_json()["success"] is True
        assert store.find_by_code("WD-003")["write_date"] == "2026-08-10"
        # 清空 → 空串
        client.post(f"/card/{card['id']}/edit", data={
            "task_code": "WD-003", "task_name": "编写日期卡", "category": "电子",
            "confirm_no_tools": "1", "confirm_no_mats": "1",
            "reminder_type": "一般提醒", "write_date": "",
        }, headers={"X-Requested-With": "XMLHttpRequest"})
        assert store.find_by_code("WD-003")["write_date"] == ""

    def test_invalid_write_date_rejected(self, client):
        """编写日期格式非法 → 校验失败"""
        resp = self._post_new(client, task_code="WD-004", extra={"write_date": "abc"})
        assert resp.get_json()["success"] is False

    def test_operation_log_label(self):
        """操作日志页 write_date 字段显示中文标签"""
        from reqman.blueprints.logs_bp import FIELD_LABELS
        assert FIELD_LABELS["write_date"] == "编写日期"



import reqman.services.amro_sync as amro_sync_mod


class TestCardListLastQuery:
    def test_no_duplicate_download_anchor(self, client, tmp_path, monkeypatch):
        """工卡列表页仅保留规范块下载，不再有冗余的 amroVerDownloadBtn 锚点。"""
        out_dir = tmp_path / "amro_out"
        out_dir.mkdir()
        monkeypatch.setattr(amro_sync_mod, "OUTPUT_DIR", out_dir)
        # 隔离其他用例残留的内存查询状态，确保渲染走持久摘要分支
        monkeypatch.setitem(amro_sync_mod.QUERY_STATUS, "full_version", {})
        (out_dir / "last_query_full_version.json").write_text(
            '{"label":"查询工卡版本","finished_at":"2026-01-01 00:00:00",'
            '"summary":"全量查询工卡版本完成","download_url":"/card/amro-version-report"}',
            encoding="utf-8",
        )
        resp = client.get("/card/list")
        html = resp.get_data(as_text=True)
        assert 'id="amroVerDownloadBtn"' not in html
        assert "amro-version-report" in html
        assert "⬇下载改版清单" in html


class TestCancelledCardsPage:
    """作废工卡子页（数据管理）：列表展示 + 彻底删除"""

    def test_page_renders(self, client):
        resp = client.get("/card/cancelled")
        assert resp.status_code == 200
        html = resp.get_data(as_text=True)
        assert "作废工卡" in html
        assert "/card/cancelled" in html   # 侧边导航子页链接

    def test_lists_cancelled_and_delete(self, app, client):
        """作废记录整卡展示（含原工卡组），删除后从列表消失；不展示作废来源列。"""
        store = app.extensions["store"]
        card = store.add("EOJC-X-1", "旧卡", "机体", "EO", "", reminder_type="重点提醒")
        store.update(card["id"], write_date="2026-01-01")
        store.mark_cancelled(card["id"], source="full_version", set_name="组A")
        try:
            html = client.get("/card/cancelled").get_data(as_text=True)
            assert "EOJC-X-1" in html
            assert "组A" in html
            assert "作废来源" not in html   # 清单不再展示作废来源列
            resp = client.post(f"/card/cancelled/{card['id']}/delete",
                               headers={"X-Requested-With": "XMLHttpRequest"})
            assert resp.get_json()["success"] is True
            assert store.find_by_code("EOJC-X-1") is None
            assert "EOJC-X-1" not in client.get("/card/cancelled").get_data(as_text=True)
        finally:
            if store.find_by_code("EOJC-X-1"):
                store.delete(store.find_by_code("EOJC-X-1")["id"])

    def test_delete_nonexistent(self, client):
        resp = client.post("/card/cancelled/999/delete",
                           headers={"X-Requested-With": "XMLHttpRequest"})
        data = resp.get_json()
        assert data["success"] is False

    def test_page_has_edit_and_restore_buttons(self, app, client):
        """作废页操作列暴露编辑/恢复按钮（编辑/恢复路由 UI 可达）"""
        store = app.extensions["store"]
        card = store.add("EOJC-X-2", "编辑按钮卡", "机体", "EO", "")
        store.mark_cancelled(card["id"], source="full_version", set_name="")
        try:
            html = client.get("/card/cancelled").get_data(as_text=True)
            assert "openEdit(" in html
            assert "restoreCard(" in html
            assert f"/card/cancelled/{card['id']}/update" not in html  # JS 提交，不写死表单 action
        finally:
            existing = store.find_by_code("EOJC-X-2")
            if existing:
                store.delete(existing["id"])

    def test_restore_cancelled_card(self, app, client):
        """恢复：cancelled=False、card_ok=False 待复核，回到工卡清单"""
        store = app.extensions["store"]
        card = store.add("EOJC-X-3", "恢复卡", "机体", "EO", "")
        store.mark_cancelled(card["id"], source="full_version", set_name="")
        try:
            resp = client.post(f"/card/cancelled/{card['id']}/restore",
                               headers={"X-Requested-With": "XMLHttpRequest"})
            assert resp.get_json()["success"] is True
            restored = store.find_by_code("EOJC-X-3")
            assert restored["cancelled"] is False
            assert restored["card_ok"] is False   # 恢复后待复核
            assert restored["id"] == card["id"]   # 同 id 保留
            assert "EOJC-X-3" not in client.get("/card/cancelled").get_data(as_text=True)
        finally:
            existing = store.find_by_code("EOJC-X-3")
            if existing:
                store.delete(existing["id"])

    def test_update_cancelled_card(self, app, client):
        """编辑作废卡：字段更新、作废标记保留、清单允许清空"""
        store = app.extensions["store"]
        card = store.add("EOJC-X-4", "编辑卡", "机体", "EO", "")
        store.mark_cancelled(card["id"], source="full_version", set_name="")
        try:
            resp = client.post(f"/card/cancelled/{card['id']}/update",
                               data={"task_code": "EOJC-X-4", "task_name": "编辑卡改名",
                                     "category": "电子", "task_type": "EO", "remark": "改",
                                     "tools_confirmed": "1", "reminder_confirmed": "1"},
                               headers={"X-Requested-With": "XMLHttpRequest"})
            assert resp.get_json()["success"] is True
            updated = store.find_by_code("EOJC-X-4")
            assert updated["task_name"] == "编辑卡改名"
            assert updated["category"] == "电子"
            assert updated["tools"] == []            # 作废卡允许清空清单
            assert updated["cancelled"] is True      # 仍保持作废
        finally:
            existing = store.find_by_code("EOJC-X-4")
            if existing:
                store.delete(existing["id"])

    def test_update_rejects_missing_fields(self, app, client):
        """编辑作废卡：缺工卡号被 400 拒绝，数据不变"""
        store = app.extensions["store"]
        card = store.add("EOJC-X-5", "校验卡", "机体", "EO", "")
        store.mark_cancelled(card["id"], source="full_version", set_name="")
        try:
            resp = client.post(f"/card/cancelled/{card['id']}/update",
                               data={"task_code": "", "task_name": "x", "category": "机体"},
                               headers={"X-Requested-With": "XMLHttpRequest"})
            data = resp.get_json()
            assert resp.status_code == 400
            assert data["success"] is False
            assert store.find_by_code("EOJC-X-5")["task_name"] == "校验卡"
        finally:
            existing = store.find_by_code("EOJC-X-5")
            if existing:
                store.delete(existing["id"])

    def test_confirm_batch_marks_and_reports_missing(self, app, client):
        """人工确认作废：批量标记 + 缺失汇报 + 来源记录"""
        store = app.extensions["store"]
        store.add("EOJC-C-1", "确认卡1", "机体", "EO", "")
        store.add("EOJC-C-2", "确认卡2", "电子", "EO", "")
        try:
            resp = client.post("/card/cancelled/confirm",
                               data={"task_codes[]": ["EOJC-C-1", "EOJC-C-2", "GHOST-1"],
                                     "source": "package_version"},
                               headers={"X-Requested-With": "XMLHttpRequest"})
            data = resp.get_json()
            assert data["success"] is True
            assert data["data"]["confirmed"] == ["EOJC-C-1", "EOJC-C-2"]
            assert data["data"]["missing"] == ["GHOST-1"]
            assert data["message"].startswith("已确认作废 2 张")
            for code in ("EOJC-C-1", "EOJC-C-2"):
                card = store.find_by_code(code)
                assert card["cancelled"] is True
                assert card["cancel_source"] == "package_version"
        finally:
            for code in ("EOJC-C-1", "EOJC-C-2"):
                existing = store.find_by_code(code)
                if existing:
                    store.delete(existing["id"])

    def test_confirm_idempotent_skip_cancelled(self, app, client):
        """人工确认作废：已作废卡幂等跳过（不重复计数、不报缺失）"""
        store = app.extensions["store"]
        card = store.add("EOJC-C-3", "幂等卡", "机体", "EO", "")
        store.mark_cancelled(card["id"], source="full_version", set_name="")
        try:
            resp = client.post("/card/cancelled/confirm",
                               data={"task_codes[]": "EOJC-C-3"},
                               headers={"X-Requested-With": "XMLHttpRequest"})
            data = resp.get_json()
            assert data["data"]["confirmed"] == []
            assert data["data"]["missing"] == []
        finally:
            existing = store.find_by_code("EOJC-C-3")
            if existing:
                store.delete(existing["id"])

    def test_confirm_rejects_empty(self, client):
        """人工确认作废：空清单 400 拒绝"""
        resp = client.post("/card/cancelled/confirm",
                           data={"task_codes[]": ""},
                           headers={"X-Requested-With": "XMLHttpRequest"})
        assert resp.status_code == 400
        assert resp.get_json()["success"] is False

    def test_edit_route_rejects_cancelled_card(self, app, client):
        """普通编辑路由拒绝作废卡（编辑须走作废页专用路由），字段不被改动"""
        store = app.extensions["store"]
        card = store.add("EOJC-E-1", "冻结卡", "机体", "EO", "")
        store.mark_cancelled(card["id"], source="full_version", set_name="")
        try:
            resp = client.post(f"/card/{card['id']}/edit",
                               data={"task_name": "越权改名", "category": "机体"},
                               headers={"X-Requested-With": "XMLHttpRequest"})
            data = resp.get_json()
            assert resp.status_code == 400
            assert data["success"] is False
            assert "作废" in data["message"]
            assert store.find_by_code("EOJC-E-1")["task_name"] == "冻结卡"
        finally:
            existing = store.find_by_code("EOJC-E-1")
            if existing:
                store.delete(existing["id"])


class TestManualsFormRoundtrip:
    """参考手册「保存 → 重新打开」必须回显（原缺陷：编辑页 GET 漏传 manuals 导致空白）。"""

    URL_A = "71-13-00-010-010-A"
    URL_B = "71-13-00-410-010-A"

    @staticmethod
    def _card_id(svc, code):
        return next(c["id"] for c in svc.list_cards() if c["task_code"] == code)

    def _create(self, client, svc, code, urls, labels, headers):
        resp = client.post("/card/new", data={
            "task_code": code, "task_name": "手册回归卡", "category": "发动机",
            "manual_type[]": ["AMM"] * len(urls),
            "manual_chapter[]": urls, "manual_label[]": labels,
            "confirm_no_tools": "1", "confirm_no_mats": "1", "confirm_no_reminder": "1",
        }, headers=headers)
        assert resp.status_code == 200, resp.get_data(as_text=True)
        return self._card_id(svc, code)

    def test_edit_page_shows_saved_manuals(self, client, svc, ajax_headers):
        """编辑页 GET 必须回显已保存地址与备注（此前模板收到 undefined → 全空白）。"""
        cid = self._create(client, svc, "RT-007-A", [self.URL_A, self.URL_B], ["手册1", "手册2"], ajax_headers)
        html = client.get(f"/card/{cid}/edit").get_data(as_text=True)
        assert 'id="manualTable"' in html
        assert self.URL_A in html and self.URL_B in html
        assert "手册1" in html and "手册2" in html

    def test_saved_manuals_reload_after_edit(self, client, svc, ajax_headers):
        """编辑保存新地址后，再次打开应显示新值、不残留旧值。"""
        cid = self._create(client, svc, "RT-008-A", [self.URL_A], ["原"], ajax_headers)
        new_url = "78-32-00-010-010-A"
        resp = client.post(f"/card/{cid}/edit", data={
            "task_code": "RT-008-A", "task_name": "手册回归卡", "category": "发动机",
            "manual_type[]": ["AMM"], "manual_chapter[]": [new_url], "manual_label[]": ["改后"],
            "confirm_no_tools": "1", "confirm_no_mats": "1", "confirm_no_reminder": "1",
        }, headers=ajax_headers)
        assert resp.status_code == 200
        html = client.get(f"/card/{cid}/edit").get_data(as_text=True)
        # 只校验「手册输入的 value 属性」，不能校验全文包含——
        # 输入框 placeholder 里就有示例章节号，全文匹配会误判。
        import re as _re
        found = _re.findall(r'name="manual_chapter\[\]"[^>]*value="([^"]*)"', html)
        assert found == [new_url], f"编辑页应只回显新值，实际 {found}"

    def test_card_detail_returns_manuals(self, client, svc, ajax_headers):
        """列表页详情弹窗数据源：详情接口必须带 manuals 字段。"""
        cid = self._create(client, svc, "RT-009-A", [self.URL_A], ["主"], ajax_headers)
        data = client.get(f"/card/{cid}", headers=ajax_headers).get_json()["data"]
        assert len(data.get("manuals") or []) == 1
        assert data["manuals"][0]["chapter"] == self.URL_A

    def test_set_form_shows_saved_manuals(self, client, svc, ajax_headers):
        """工卡组编辑页同样要回显（同一缺陷的另一入口）。"""
        for code in ("RT-SET-1", "RT-SET-2"):
            svc.add_card(code, "组内卡", "发动机")
        set_data = svc.add_card_set("手册组", "d", "发动机",
                                    card_codes=["RT-SET-1", "RT-SET-2"])
        sid = set_data["id"]
        client.post(f"/card/sets/{sid}/edit", data={
            "name": "手册组", "description": "d", "category": "发动机",
            "card_codes[]": ["RT-SET-1", "RT-SET-2"],
            "manual_type[]": ["AMM"], "manual_chapter[]": [self.URL_A], "manual_label[]": ["组手册"],
            "confirm_no_tools": "1", "confirm_no_mats": "1", "confirm_no_reminder": "1",
        }, headers=ajax_headers)
        html = client.get(f"/card/sets/{sid}/edit").get_data(as_text=True)
        assert 'id="manualTable"' in html
        assert self.URL_A in html


class TestSetDetailData:
    """工卡组详情数据完整性。

    历史：详情靠列表页内嵌整表 JSON（var sets = [...]），数据大且容易与接口漂移。
    现改为按 ID 请求 /card/sets/<id>，故此处校验接口返回。
    """

    def test_set_detail_api_returns_manuals(self, client, svc):
        """端到端：详情接口必须含 manuals，否则详情弹窗显示「无」。"""
        for code in ("CP-1", "CP-2"):
            svc.add_card(code, "卡", "发动机")
        created = svc.add_card_set(
            "完整性组", "d", "发动机", card_codes=["CP-1", "CP-2"],
            manuals=[{"chapter": "71-13-00-410-010-A", "type": "AMM", "label": "组手册"}])
        data = client.get(f"/card/sets/{created['id']}",
                          headers={"X-Requested-With": "XMLHttpRequest"}).get_json()["data"]
        assert data.get("manuals"), f"详情接口 manuals 为空：{list(data.keys())}"
        assert data["manuals"][0]["label"] == "组手册"

    def test_set_list_page_delegates_to_shared_detail(self, client, svc):
        """列表页不再自带详情渲染，统一走 ReqManDetail。"""
        svc.add_card_set("委派组", "d", "发动机")
        html = client.get("/card/sets").get_data(as_text=True)
        assert "ReqManDetail.open" in html
        assert "var sets = [{" not in html, "列表页仍在内存中内嵌整表数据"

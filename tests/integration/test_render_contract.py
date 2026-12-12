"""第一层：页面契约测试 —— 渲染出的字段值必须等于模型里的值。

为什么需要这一层（2026-11 教训）：
  此前 12 项「审计测试」只检查源码里有没有 `manuals` 字样，注入
  「键存在但恒为空」或「路由丢弃正确值」两种缺陷时全部绿灯。字符串
  存在性不构成保障——必须比对**渲染结果与库值**。

分层约定：
  - 本文件 = 基础层：所有表单/详情页的字段渲染契约，覆盖绝大多数「漏传参数、
    传错变量、引用错对象」缺陷，新增字段时只需扩展参数表，不必新增测试函数。
  - 路由冒烟（test_route_smoke.py）= 中间层：所有 GET 路由无 500。
  - 各业务专用测试 = 专用层：撤销过滤、下载不重匹配等特定分支逻辑。
"""
import re
from typing import ClassVar

import pytest

AIRNAV = "http://tp3.sichuanair.com:8000/airnavx"
AJAX = {"X-Requested-With": "XMLHttpRequest"}

# 表单页里 input/textarea/select 的名字 → 模型字段
CARD_INPUT_FIELDS = {
    "task_code": "task_code",
    "task_name": "task_name",
    "category": "category",
    "task_type": "task_type",
    "remark": "remark",
    "write_date": "write_date",
    "reminder_type": "reminder_type",
}
AIRCRAFT_INPUT_FIELDS = {
    "reg": "reg",
    "model": "model",
    "engine": "engine",
    "fsn": "fsn",
    "msn": "msn",
    "apu": "apu",
}
SET_INPUT_FIELDS = {
    "name": "name",
    "description": "description",
    "category": "category",
    "reminder_type": "reminder_type",
}


def _input_values(html: str, name: str) -> list[str]:
    """抽取 name="X" 控件的值（input / textarea / select 三种形态）。

    - input/textarea：值在 value 属性或标签体内；属性可能跨行书写，
      必须先定位标签边界再取值，不能用跨行贪婪正则（会吞掉后续 HTML）。
    - select：没有 value 属性，选中项由 `<option selected>` 表达。
    """
    values = []
    for tag in re.finditer(r"<(?:input|textarea)\b[^>]*>", html, re.DOTALL):
        markup = tag.group(0)
        if f'name="{name}"' not in markup:
            continue
        for attr in re.finditer(r'value="([^"]*)"', markup):
            values.append(attr.group(1))
    if not values:
        for m in re.finditer(rf'<textarea\b[^>]*name="{re.escape(name)}"[^>]*>(.*?)</textarea>',
                              html, re.DOTALL):
            values.append(m.group(1))
    if not values:
        # select：取 selected 的 option
        for sel in re.finditer(
                rf'<select\b[^>]*name="{re.escape(name)}"[^>]*>(.*?)</select>', html, re.DOTALL):
            for opt in re.finditer(r'<option[^>]*value="([^"]*)"[^>]*selected', sel.group(1)):
                values.append(opt.group(1))
    return values


def _row_values(html: str, name: str) -> list[str]:
    """抽取动态行控件（tool_name[] 等）的全部 value 值。"""
    values = []
    for tag in re.finditer(r"<(?:input|textarea)\b[^>]*>", html, re.DOTALL):
        markup = tag.group(0)
        if f'name="{name}"' not in markup:
            continue
        for attr in re.finditer(r'value="([^"]*)"', markup):
            values.append(attr.group(1))
    return values


def _seed_full_card(svc):
    """建一张「所有字段都非默认值」的工卡——能暴露任何字段丢失。

    卡号加随机后缀：app fixture 为模块级，跨测试复用同一个库，
    固定卡号会撞「已存在」。
    """
    import uuid
    suffix = uuid.uuid4().hex[:8]
    svc.add_card(f"CONTRACT-{suffix}", "契约卡", "发动机", "RST", "契约备注")
    card = svc.get_card(svc.list_cards()[0]["id"])
    svc.update_card(card["id"],
                    task_type="A",
                    write_date="2026-11-17",
                    reminder_type="一般提醒",
                    reminder_confirmed=True,
                    tools=[{"device_name": "契约工具", "part_number": "T-1",
                            "quantity": "2", "remark": "工具备注", "usage_type": "必须使用"}],
                    materials=[{"material_name": "契约航材", "part_number": "M-1",
                                "quantity": "3", "remark": "航材备注", "usage_type": "必须使用"}],
                    manuals=[{"type": "AMM", "chapter": f"71-13-00-010-01{suffix[:1]}-A", "label": "契约手册"}])
    return svc.get_card(card["id"])


def _seed_full_set(svc):
    import uuid
    suffix = uuid.uuid4().hex[:8]
    codes = [f"CONTRACT-S{suffix}A", f"CONTRACT-S{suffix}B"]
    for code in codes:
        svc.add_card(code, "组内卡", "发动机")
    created = svc.add_card_set(f"契约组{suffix}", "契约组说明", "发动机", card_codes=codes)
    svc.update_card_set(created["id"],
                         reminder_type="重点提醒",
                         reminder_confirmed=True,
                         tools=[{"device_name": "组工具", "part_number": "GT-1",
                                 "quantity": "4", "remark": "组工具备注", "usage_type": "必须使用"}],
                         materials=[{"material_name": "组航材", "part_number": "GM-1",
                                     "quantity": "5", "remark": "组航材备注", "usage_type": "必须使用"}],
                         manuals=[{"type": "AMM", "chapter": f"71-13-00-410-01{suffix[:1]}-A", "label": "组手册"}])
    return svc.get_card_set(created["id"])


def _seed_full_aircraft(svc):
    """建一架所有字段都非默认值的飞机。"""
    import uuid

    suffix = uuid.uuid4().hex[:4].upper()
    svc.add_aircraft(reg=f"B-{suffix}", model="A330-300", engine="TRENT700",
                     fsn=f"9{suffix[:2]}", msn=f"077{suffix[:2]}", apu="GTCP331")
    return next(a for a in svc.list_aircraft() if a["reg"] == f"B-{suffix}")


# ============ 工卡表单 / 工卡组表单 / 飞机表单：字段渲染值 == 库值 ============
class TestFormRenderContract:
    """漏传参数、传错变量名、引用错对象——三种缺陷本类都能抓到。"""

    @pytest.mark.parametrize(("field", "model_key"), CARD_INPUT_FIELDS.items())
    def test_card_form_field_matches_model(self, client, svc, field, model_key):
        card = _seed_full_card(svc)
        html = client.get(f"/card/{card['id']}/edit").get_data(as_text=True)
        rendered = _input_values(html, field)
        assert rendered, f"工卡表单缺少 {field} 控件"
        expected = str(card.get(model_key) or "")
        assert expected in rendered, (
            f"工卡表单 {field} 渲染值 {rendered} 不含库值 {expected!r}——"
            f"路由可能漏传或模板引用了错误变量")

    @pytest.mark.parametrize(("field", "model_key"), SET_INPUT_FIELDS.items())
    def test_set_form_field_matches_model(self, client, svc, field, model_key):
        set_data = _seed_full_set(svc)
        html = client.get(f"/card/sets/{set_data['id']}/edit").get_data(as_text=True)
        rendered = _input_values(html, field)
        assert rendered, f"工卡组表单缺少 {field} 控件"
        expected = str(set_data.get(model_key) or "")
        assert expected in rendered, (
            f"工卡组表单 {field} 渲染值 {rendered} 不含库值 {expected!r}")

    @pytest.mark.parametrize(("field", "model_key"), AIRCRAFT_INPUT_FIELDS.items())
    def test_aircraft_form_field_matches_model(self, client, svc, field, model_key):
        """飞机表单此前只有「能打开」的状态码断言，字段渲染无守卫。"""
        ac = _seed_full_aircraft(svc)
        html = client.get(f"/card/aircraft/{ac['id']}/edit").get_data(as_text=True)
        rendered = _input_values(html, field)
        assert rendered, f"飞机表单缺少 {field} 控件"
        expected = str(ac.get(model_key) or "")
        assert expected in rendered, (
            f"飞机表单 {field} 渲染值 {rendered} 不含库值 {expected!r}")

    @pytest.mark.parametrize(("field", "model_key"), AIRCRAFT_INPUT_FIELDS.items())
    def test_aircraft_new_form_is_empty(self, client, field, model_key):
        """新建页所有字段为空——避免残留上一个对象的值。"""
        html = client.get("/card/aircraft/new").get_data(as_text=True)
        assert _input_values(html, field) == [""], f"新建页 {field} 不应有初值"

    def test_card_form_rows_match_model(self, client, svc):
        """三条动态行（工具/航材/手册）都必须渲染库里的值——不是仅容器存在。"""
        card = _seed_full_card(svc)
        html = client.get(f"/card/{card['id']}/edit").get_data(as_text=True)
        assert "契约工具" in _row_values(html, "tool_name[]")
        assert "契约航材" in _row_values(html, "mat_name[]")
        assert any(v.startswith("71-13-00-010") for v in _row_values(html, "manual_chapter[]")), \
            "工卡表单未渲染已存的手册地址"

    def test_set_form_rows_match_model(self, client, svc):
        """工卡组同样：三块动态行都要回显真实值。"""
        set_data = _seed_full_set(svc)
        html = client.get(f"/card/sets/{set_data['id']}/edit").get_data(as_text=True)
        assert "组工具" in _row_values(html, "tool_name[]"), "工卡组表单未渲染组工具"
        assert "组航材" in _row_values(html, "mat_name[]"), "工卡组表单未渲染组航材"
        assert any(v.startswith("71-13-00-410") for v in _row_values(html, "manual_chapter[]")), \
            "工卡组表单未渲染已存的手册地址"

    def test_edit_roundtrip_reflects_update(self, client, svc):
        """改后再打开：显示新值且不残留旧值（覆盖「渲染了但渲染的是旧数据」）。"""
        card = _seed_full_card(svc)
        new_url = "78-32-00-010-010-A"
        client.post(f"/card/{card['id']}/edit", data={
            "task_code": card["task_code"], "task_name": "改名后", "category": "电子",
            "manual_type[]": ["AMM"], "manual_chapter[]": [new_url], "manual_label[]": ["新手册"],
            "confirm_no_tools": "1", "confirm_no_mats": "1", "confirm_no_reminder": "1",
        }, headers=AJAX)
        html = client.get(f"/card/{card['id']}/edit").get_data(as_text=True)
        assert "改名后" in _input_values(html, "task_name")
        assert "电子" in _input_values(html, "category")
        assert new_url in " ".join(_row_values(html, "manual_chapter[]"))
        assert "71-13-00-010" not in " ".join(_row_values(html, "manual_chapter[]"))


# ============ 详情弹窗数据源：接口返回 vs 库值 ============
class TestDetailDataContract:
    """详情弹窗走接口取数，接口字段必须与库一致（此前列表页内嵌 dict 漏键即此缺陷）。"""

    def test_card_detail_matches_model(self, client, svc):
        card = _seed_full_card(svc)
        data = client.get(f"/card/{card['id']}", headers=AJAX).get_json()["data"]
        for key in ("task_code", "task_name", "category", "reminder_type", "remark"):
            assert data.get(key) == card.get(key), f"详情接口 {key} 与库不一致"
        assert len(data.get("tools") or []) == 1
        assert len(data.get("materials") or []) == 1
        assert len(data.get("manuals") or []) == 1

    def test_set_detail_matches_model(self, client, svc):
        set_data = _seed_full_set(svc)
        data = client.get(f"/card/sets/{set_data['id']}", headers=AJAX).get_json()["data"]
        for key in ("name", "description", "category", "reminder_type"):
            assert data.get(key) == set_data.get(key), f"工卡组详情接口 {key} 与库不一致"
        assert data.get("manuals"), "工卡组详情接口缺 manuals"

    def test_set_detail_api_carries_dynamic_blocks(self, client, svc):
        """详情改由接口取数后，三块动态数据必须由接口完整返回。"""
        set_data = _seed_full_set(svc)
        data = client.get(f"/card/sets/{set_data['id']}", headers=AJAX).get_json()["data"]
        assert data["tools"][0]["device_name"] == "组工具"
        assert data["materials"][0]["material_name"] == "组航材"
        assert data["manuals"][0]["chapter"].startswith("71-13-00-410")

    def test_list_pages_do_not_embed_full_data(self, client, svc):
        """列表页不再内嵌整表 JSON（详情按 ID 取），避免重复数据与内存膨胀。"""
        _seed_full_set(svc)
        for url, var in (("/card/sets", "sets"), ("/card/list", "cards"),
                         ("/card/cancelled", "cards"), ("/card/aircraft", "ac_list")):
            html = client.get(url).get_data(as_text=True)
            assert f"var {var} = [{{" not in html, f"{url} 仍在页面内嵌整表数据"

    def test_cancelled_card_detail_api_has_manuals(self, client, svc):
        """作废卡详情走同一接口，必须带回参考手册与作废标记。"""
        card = _seed_full_card(svc)
        svc.store.mark_cancelled(card["id"], source="test", set_name="")
        data = client.get(f"/card/{card['id']}", headers=AJAX).get_json()["data"]
        assert data.get("cancelled") is True, "详情接口未返回作废标记"
        assert data.get("manuals"), "作废卡详情缺参考手册"
        assert data.get("cancelled_at"), "作废卡详情缺作废日期"


# ============ 列表页：必须渲染出库里刚建的那一行 ============
class TestListPageShowsSeededRow:
    """列表页断言从「能打开（200）」升级为「能看到刚建的数据」。

    原来 TestCardAPI/TestAircraftAPI 里大量 `assert status_code == 200` 只证明
    路由没崩，页面把数据渲染成空白也照样通过。本类补上数据级校验。
    """

    def test_card_list_shows_new_card(self, client, svc):
        import uuid

        code = f"LIST-{uuid.uuid4().hex[:8]}"
        svc.add_card(code, "列表可见卡", "发动机")
        html = client.get("/card/list").get_data(as_text=True)
        assert code in html, "工卡列表页未渲染新建的工卡号"
        assert "列表可见卡" in html

    def test_set_list_shows_new_set(self, client, svc):
        import uuid

        suffix = uuid.uuid4().hex[:6]
        codes = [f"LSET-{suffix}A", f"LSET-{suffix}B"]
        for c in codes:
            svc.add_card(c, "组内卡", "机体")
        created = svc.add_card_set(f"列表组{suffix}", "组描述", "机体", card_codes=codes)
        html = client.get("/card/sets").get_data(as_text=True)
        assert f"列表组{suffix}" in html, "工卡组列表页未渲染新建组名"
        # description 只在详情展示；详情已改走接口，故校验接口返回值
        data = client.get(f"/card/sets/{created['id']}", headers=AJAX).get_json()["data"]
        assert data.get("description") == "组描述", "工卡组详情接口缺组描述"

    def test_aircraft_list_shows_new_aircraft(self, client, svc):
        ac = _seed_full_aircraft(svc)
        html = client.get("/card/aircraft").get_data(as_text=True)
        assert ac["reg"] in html, "飞机列表页未渲染新建机号"
        assert ac["model"] in html, "飞机列表页未渲染机型"
        assert ac["msn"] in html, "飞机列表页未渲染 MSN"

    def test_cancelled_list_shows_cancelled_card(self, client, svc):
        import uuid

        code = f"CLIST-{uuid.uuid4().hex[:8]}"
        svc.add_card(code, "作废可见卡", "电子")
        card = next(c for c in svc.list_cards() if c["task_code"] == code)
        svc.store.mark_cancelled(card["id"], source="test", set_name="")
        html = client.get("/card/cancelled").get_data(as_text=True)
        assert code in html, "作废页未渲染刚作废的工卡号"


class TestValidationFailureBackfill:
    """校验失败重渲染时，用户已填的三块表格不得丢失（回填契约）。"""

    def test_set_form_backfills_tools_and_manuals(self, client, svc):
        """工卡组：必填缺失触发重渲染，已填工具/手册需原样带回。

        `_set_form_render_kwargs` 曾只回填 manuals，且模板当时读 set.tools
        导致回填无效；模板统一为路由传参后必须三块都回填。
        """
        for n in ("BF-1", "BF-2"):
            svc.add_card(n, "组内卡", "机体")
        sid = svc.add_card_set("回填组", "d", "机体", card_codes=["BF-1", "BF-2"])["id"]
        resp = client.post(f"/card/sets/{sid}/edit", data={
            "name": "改名后", "category": "",          # category 必填缺失 → 重渲染
            "tool_name[]": ["回填工具"], "tool_pn[]": ["TP-1"], "tool_qty[]": ["9"],
            "tool_remark[]": [""], "tool_type[]": ["必须使用"],
            "manual_chapter[]": ["http://tp3.sichuanair.com:8000/airnavx/x"],
            "manual_label[]": ["回填手册"],
        })
        html = resp.get_data(as_text=True)
        assert resp.status_code == 200 and "text/html" in resp.content_type
        assert "回填工具" in _row_values(html, "tool_name[]"), "重渲染后工具丢失"
        assert "回填手册" in _row_values(html, "manual_label[]"), "重渲染后手册丢失"
        assert "改名后" in _input_values(html, "name"), "重渲染后组名丢失"

    def test_card_form_backfills_manuals(self, client, svc):
        """工卡：同一条路径的回归（此前只工卡组有缺陷）。"""
        import uuid

        code = f"BF-{uuid.uuid4().hex[:6]}"
        svc.add_card(code, "回填卡", "发动机")
        cid = next(c["id"] for c in svc.list_cards() if c["task_code"] == code)
        resp = client.post(f"/card/{cid}/edit", data={
            "task_code": code, "task_name": "卡改名", "category": "",   # 缺专业
            "manual_chapter[]": ["http://tp3.sichuanair.com:8000/airnavx/y"],
            "manual_label[]": ["卡回填手册"],
        })
        html = resp.get_data(as_text=True)
        assert "卡回填手册" in _row_values(html, "manual_label[]"), "工卡重渲染后手册丢失"
        assert "卡改名" in _input_values(html, "task_name")


class TestAllValidationFailuresRerender:
    """三类校验失败都必须重渲染（回填），而不是 302 重定向。

    历史缺陷：`_parse_and_validate_tools_mats` / `_parse_reminder` /
    `_parse_manuals` 在非 AJAX 时直接 `return redirect(...)`，绕过了
    `*_form_render_kwargs`——用户在长表单里填十几行工具/航材/手册，
    只因漏选提醒类型就全部丢失。
    """

    @staticmethod
    def _seed(client, svc):
        import uuid

        code = f"AF-{uuid.uuid4().hex[:6]}"
        svc.add_card(code, "全路径卡", "发动机")
        cid = next(c["id"] for c in svc.list_cards() if c["task_code"] == code)
        return code, cid

    _BASE: ClassVar[dict] = {
        "task_name": "改名后",
        "category": "发动机",
        "tool_name[]": ["保留工具"], "tool_pn[]": ["TP-1"], "tool_qty[]": ["7"],
        "tool_remark[]": [""], "tool_type[]": ["必须使用"],
        "manual_chapter[]": ["http://tp3.sichuanair.com:8000/airnavx/keep"],
        "manual_label[]": ["保留手册"],
    }

    def _assert_rerendered_with_content(self, resp, extra_marker):
        assert resp.status_code == 200, f"应为重渲染 200，实际 {resp.status_code}"
        assert "text/html" in resp.content_type
        html = resp.get_data(as_text=True)
        assert "保留工具" in _row_values(html, "tool_name[]"), "重渲染后工具丢失"
        assert "保留手册" in _row_values(html, "manual_label[]"), "重渲染后手册丢失"
        assert "改名后" in _input_values(html, "task_name"), "重渲染后名称丢失"
        assert extra_marker in html or "__flashes" in html, "未显示错误提示"

    def test_missing_reminder_rerenders(self, client, svc):
        """缺提醒类型 → 重渲染（此前 302，内容全丢）。"""
        code, cid = self._seed(client, svc)
        data = {**self._BASE, "task_code": code, "confirm_no_tools": "1",
                "confirm_no_mats": "1"}          # 无 reminder_type 也无确认
        self._assert_rerendered_with_content(
            client.post(f"/card/{cid}/edit", data=data), "提醒类型")

    def test_missing_tool_confirmation_rerenders(self, client, svc):
        """未填工具且未确认无工具 → 重渲染，且手册/名称仍需回填。

        本用例本身没有工具（这正是被拒原因），故只校验其余字段不丢失。
        """
        code, cid = self._seed(client, svc)
        data = {"task_code": code, "task_name": "改名后", "category": "发动机",
                "reminder_type": "一般提醒", "confirm_no_mats": "1",
                "manual_chapter[]": ["http://tp3.sichuanair.com:8000/airnavx/keep"],
                "manual_label[]": ["保留手册"]}
        resp = client.post(f"/card/{cid}/edit", data=data)
        assert resp.status_code == 200, f"应为重渲染 200，实际 {resp.status_code}"
        html = resp.get_data(as_text=True)
        assert "保留手册" in _row_values(html, "manual_label[]"), "重渲染后手册丢失"
        assert "改名后" in _input_values(html, "task_name"), "重渲染后名称丢失"

    def test_invalid_manual_url_rerenders(self, client, svc):
        """非法手册前缀 → 重渲染（此前 302）。"""
        code, cid = self._seed(client, svc)
        data = {**self._BASE, "task_code": code, "reminder_type": "一般提醒",
                "confirm_no_tools": "1", "confirm_no_mats": "1",
                "manual_chapter[]": ["http://evil.example.com/x"], "manual_label[]": ["保留手册"]}
        resp = client.post(f"/card/{cid}/edit", data=data)
        assert resp.status_code == 200, "非法手册地址应重渲染而非重定向"
        body = resp.get_data(as_text=True)
        assert "章节号" in body and "manual_chapter" in body, "未提示章节号格式错误"
        assert "保留工具" in _row_values(resp.get_data(as_text=True), "tool_name[]")

    def test_set_form_all_paths_rerender(self, client, svc):
        """工卡组走同一套处理。"""
        for n in ("AS-1", "AS-2"):
            svc.add_card(n, "组内卡", "机体")
        sid = svc.add_card_set("路径组", "d", "机体", card_codes=["AS-1", "AS-2"])["id"]
        data = {"name": "组改名", "category": "机体",
                "card_codes[]": ["AS-1", "AS-2"],
                "tool_name[]": ["组工具"], "tool_pn[]": ["GT"], "tool_qty[]": ["1"],
                "tool_remark[]": [""], "tool_type[]": ["必须使用"],
                "manual_chapter[]": ["http://tp3.sichuanair.com:8000/airnavx/g"],
                "manual_label[]": ["组手册"],
                "confirm_no_mats": "1"}            # 缺 reminder
        resp = client.post(f"/card/sets/{sid}/edit", data=data)
        assert resp.status_code == 200
        html = resp.get_data(as_text=True)
        assert "组工具" in _row_values(html, "tool_name[]")
        assert "组手册" in _row_values(html, "manual_label[]")
        assert "组改名" in _input_values(html, "name")


class TestPreviewManualsEndToEnd:
    """端到端：工卡填手册 → 匹配 → 预览页下拉可用（2026-11 ACM 卡缺陷）。"""

    def test_preview_shows_manuals_count(self, client, store):
        """预览页内嵌的 manuals-summary 必须反映已填手册条数。"""
        import uuid

        code = f"ACM-{uuid.uuid4().hex[:6]}"
        svc = client.application.extensions["card_service"]
        svc.add_card(code, "ACM检查", "机体")
        card = next(c for c in svc.list_cards() if c["task_code"] == code)
        svc.update_card(card["id"],
                        tools_confirmed=True, materials_confirmed=True,
                        reminder_confirmed=True, reminder_type="一般提醒",
                        manuals=[{"type": "AMM", "chapter": "71-13-00-010-010-A",
                                  "label": "手册1"},
                                 {"type": "IPC", "chapter": "24-21-51-81B",
                                  "label": "手册2"}])
        pkg = store.save_work_package({
            "reg": "B-302S", "description": "32A端到端", "date": "2026-11-26",
            "aircraft_info": {"reg": "B-302S", "description": "32A端到端"},
            "all_items": [{"task_code": code, "task_name": "ACM检查", "category": "机体",
                           "task_type": "RST", "source": "例行"}],
        })
        pid = pkg["package_id"]
        assert client.post(f"/packages/{pid}/rematch", headers=AJAX).status_code == 200

        resp = client.get("/generate/manuals-summary",
                          query_string={"package_id": pid}, headers=AJAX)
        assert resp.get_json()["data"]["机体"] == 2, "预览页下拉应显示 2 条"

        worklist = client.get("/generate/manuals-worklist",
                              query_string={"package_id": pid, "category": "机体"},
                              headers=AJAX)
        assert worklist.status_code == 200
        urls = [m["chapter"] for g in worklist.get_json()["data"]["groups"] for m in g["manuals"]]
        assert len(urls) == 2

    def test_preview_html_has_export_dropdown(self, client, store):
        """预览页必须渲染「下载参考手册」下拉容器。"""
        import uuid

        code = f"ACM-{uuid.uuid4().hex[:6]}"
        svc = client.application.extensions["card_service"]
        svc.add_card(code, "ACM检查", "机体")
        pkg = store.save_work_package({
            "reg": "B-302S", "description": "下拉测试", "date": "2026-11-26",
            "aircraft_info": {"reg": "B-302S", "description": "下拉测试"},
            "all_items": [{"task_code": code, "task_name": "ACM检查", "category": "机体",
                           "task_type": "RST", "source": "例行"}],
        })
        pid = pkg["package_id"]
        client.post(f"/packages/{pid}/rematch", headers=AJAX)
        html = client.get(f"/generate?package_id={pid}").get_data(as_text=True)
        assert 'id="manualExportBtn"' in html
        assert 'id="manualCategoryMenu"' in html
        assert "/generate/manuals-summary" in html


class TestPreviewWorkNameUsesSetName:
    """预览页「工作名称」列：工卡组优先显示组名（2026-11 备用区缺陷）。

    缺陷：工具区/航材区已做 `set_name or task_name` 回退，备用区只写 task_name，
    导致同一工卡组的多个子卡在备用区被显示成互不相同的子卡名
    （如「…（9DA3）」与「…（9DA9）」），看不出同属一组。
    """

    SET = "功能检查皮托管加热器的绝缘电阻"

    def _make_package(self, client, store):
        """构造一个工卡组，其子卡带不同 task_name、共用同一 set_name。"""
        import uuid

        suffix = uuid.uuid4().hex[:6]
        set_code = f"SET-{suffix}"
        svc = client.application.extensions["card_service"]
        codes = [f"{set_code}-A", f"{set_code}-B"]
        tails = ["9DA3", "9DA9"]
        for code, tail in zip(codes, tails, strict=True):
            svc.add_card(code, f"{self.SET}（{tail}）", "机体")
        # 工卡组：带「检查有问题领用」航材 → 进入备用区
        svc.add_card_set(
            name=self.SET, description="", category="机体", card_codes=codes,
            materials=[{
                "material_name": "GASKET",
                "part_number": "PN-GASKET",
                "quantity": "1",
                "usage_type": "检查有问题领用",
            }],
            tools_confirmed=True, materials_confirmed=True,
            reminder_confirmed=True, reminder_type="一般提醒",
        )

        pkg = store.save_work_package({
            "reg": "B-302S", "description": "32A备用区", "date": "2026-11-26",
            "aircraft_info": {"reg": "B-302S", "description": "32A备用区"},
            "all_items": [
                {"task_code": code, "task_name": f"{self.SET}（{tail}）",
                 "category": "机体", "task_type": "RST", "source": "例行"}
                for code, tail in zip(codes, tails, strict=True)
            ],
        })
        pid = pkg["package_id"]
        assert client.post(f"/packages/{pid}/rematch", headers=AJAX).status_code == 200
        return pid

    def test_spare_shows_group_name(self, client, store):
        pid = self._make_package(client, store)
        html = client.get("/generate", query_string={"package_id": pid}).get_data(as_text=True)
        idx = html.find("备用工具航材")
        assert idx > 0, "预览页缺少备用区"
        spare = html[idx:]
        assert self.SET in spare, "备用区未显示工卡组名"

    def test_spare_does_not_leak_child_suffix(self, client, store):
        """子卡后缀只应出现在 getattr(task_name) 场景，不应作为工作名称显示。"""
        pid = self._make_package(client, store)
        html = client.get("/generate", query_string={"package_id": pid}).get_data(as_text=True)
        spare = html[html.find("备用工具航材"):]
        for tail in ("（9DA3）", "（9DA9）"):
            assert tail not in spare, f"备用区仍显示子卡名 {tail}"

    def test_three_regions_share_macro(self):
        """工具区/航材区/备用区必须共用同一命名宏，防止再次漂移。"""
        from pathlib import Path

        root = Path(__file__).resolve().parents[2]
        html = (root / "src/reqman/templates/generate/form.html").read_text(encoding="utf-8")
        assert "macro work_name" in html, "缺少统一命名宏"
        for var in ("t", "m", "s"):
            assert f"{{{{ work_name({var}) }}}}" in html, f"{var} 未使用 work_name 宏"
        # 不得再出现裸 task_name 作为工作名称列
        assert "s.task_name or ''" not in html, "备用区仍用裸 task_name"

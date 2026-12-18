"""T6/T7 工卡版本域：全库检查、作废标记、改版清单 Excel、提醒单附加区块（全 mock）"""
import asyncio
import io
import re
import zipfile

import openpyxl
import pytest

from reqman.services import amro_sync


def _run(coro):
    return asyncio.run(coro)


def _jcrow(jcno, wd, task="RST", zy="电子", title="检查救生衣"):
    """TD_JC_*_LIST 行（WRITE_DATE 为版本主轴，两清单零缺失）"""
    return {"JC_NO": jcno, "WRITE_DATE": wd, "TASK": task, "ZY": zy, "JCTITLE": title}


@pytest.fixture
def fake_amro_cards():
    """SMJC：库内例行卡（含改版 1 张）；非 SMJC 插件一律返回空（EO 卡走实体直查 mock）"""
    async def fetch(client, cookies, plugin, base_form, **kw):
        if plugin == "TD_JC_SMJC_LIST":
            return [_jcrow("CSCA320-256652-01-1-X", "2026-08-01 09:00:00")]
        return []
    return fetch


@pytest.fixture
def fake_eo_query():
    """EOJC 列表按卡号查询 mock：两张在册 EO 卡各返回 1 条有效记录，其余查无（data []）。"""
    codes = {"EOJC-A320-31-2026-007-A": "2026-07-15 14:00:00",
             "EOJC-A320-99-2026-999-Z": "2026-07-20 08:00:00"}

    async def query(client, cookies, plugin, form, **kw):
        assert plugin == "TD_JC_ALL_EOJC_LIST"
        code = form.get("jcNo")
        if code in codes:
            return {"code": 200, "data": [{"JC_NO": code, "WRITE_DATE": codes[code]}]}
        return {"code": 200, "data": []}
    return query


class TestFullVersionCheck:
    def test_revised_updates_card_and_logs(self, json_store, fake_amro_cards, monkeypatch):
        monkeypatch.setattr(amro_sync.amro.time, "monotonic", lambda: 1e9)
        monkeypatch.setattr(amro_sync.amro.time, "sleep", lambda s: None)
        r = json_store.add("CSCA320-256652-01-1-X", "检查救生衣", "电子", "RST", "")
        log_time_before = json_store.get(r["id"])["log_time"]
        logs_before = len(json_store._read()["card_logs"])
        rep = _run(amro_sync.full_version_check(json_store, None, {}, fetch=fake_amro_cards))
        card = json_store.get(r["id"])
        assert card["write_date"] == "2026-08-01 09:00:00"
        # 原库无编写日期、本次被填入 → 归入「新增」而非「改版」
        assert len(rep["revised"]) == 0
        assert rep["new_added"][0]["old_wd"] == "" and rep["new_added"][0]["new_wd"] == "2026-08-01 09:00:00"
        # 版本检查是自动行为：不写日志、不刷新"新建/编辑时间"（变化以改版清单为准）
        assert len(json_store._read()["card_logs"]) == logs_before
        assert json_store.get(r["id"])["log_time"] == log_time_before

    def test_cancelled_report_only_without_store(self, json_store, fake_amro_cards,
                                                 fake_eo_query, monkeypatch):
        """版本检查检测到查无工卡 → 仅入报告（待人工确认），不自动作废。"""
        monkeypatch.setattr(amro_sync.amro.time, "monotonic", lambda: 1e9)
        monkeypatch.setattr(amro_sync.amro.time, "sleep", lambda s: None)
        r = json_store.add("EOJC-A320-57-2025-002-B", "卡", "机体", "", "")
        rep = _run(amro_sync.full_version_check(json_store, None, {},
                                                fetch=fake_amro_cards, query=fake_eo_query))
        assert "EOJC-A320-57-2025-002-B" in [c["task_code"] for c in rep["cancelled"]]
        card = json_store.get(r["id"])
        assert card is not None                        # 同 id 保留
        assert card["cancelled"] is False              # 不自动作废，待人工确认

    def test_cancelled_moved_to_library(self, json_store, fake_amro_cards, fake_eo_query,
                                        monkeypatch):
        """人工确认作废（mark_cancelled）→ 同 id 保留主库，承接元数据，报告照旧。"""
        monkeypatch.setattr(amro_sync.amro.time, "monotonic", lambda: 1e9)
        monkeypatch.setattr(amro_sync.amro.time, "sleep", lambda s: None)
        r = json_store.add("EOJC-A320-57-2025-002-B", "旧卡", "机体", "EO", "",
                           reminder_type="重点提醒")
        json_store.update(r["id"], write_date="2026-01-01", tools_confirmed=True)
        rep = _run(amro_sync.full_version_check(json_store, None, {},
                                                fetch=fake_amro_cards, query=fake_eo_query))
        # 模拟人工确认：在报告中确认第一张待作废卡
        for item in rep["cancelled"]:
            card = json_store.find_by_code(item["task_code"])
            json_store.mark_cancelled(card["id"], source="full_version", set_name="")
        assert json_store.get(r["id"]) is not None       # 主库同 id 保留
        card = json_store.find_by_code("EOJC-A320-57-2025-002-B")
        assert card["cancelled"] is True
        assert card["task_name"] == "旧卡" and card["category"] == "机体"
        assert card["id"] == r["id"]
        assert card["cancel_source"] == "full_version"
        assert card["cancelled_at"]
        assert card["reminder_type"] == "重点提醒"     # 承接原卡全部信息
        assert card["tools_confirmed"] is True and card["write_date"] == "2026-01-01"
        assert card["card_ok"] is False                  # 恢复后待复核语义：作废卡 card_ok 置 False
        assert rep["cancelled"][0]["task_code"] == "EOJC-A320-57-2025-002-B"   # 报告照旧

    def test_checked_count_excludes_dp(self, json_store, fake_amro_cards, fake_eo_query,
                                       monkeypatch):
        """checked = 参与比对的非 DP 卡数（DP 跳过不计数）；不再调用 EOJC 深分页。"""
        monkeypatch.setattr(amro_sync.amro.time, "monotonic", lambda: 1e9)
        monkeypatch.setattr(amro_sync.amro.time, "sleep", lambda s: None)
        json_store.add("CSCA320-256652-01-1-X", "检查救生衣", "电子", "RST", "")
        json_store.add("EOJC-A320-57-2025-002-B", "旧卡", "机体", "EO", "")
        json_store.add("DP1000000739", "DP项目卡", "机体", "", "")
        plugins = []

        async def fetch(client, cookies, plugin, base_form, **kw):
            plugins.append(plugin)
            return await fake_amro_cards(client, cookies, plugin, base_form, **kw)

        rep = _run(amro_sync.full_version_check(json_store, None, {}, fetch=fetch,
                                                query=fake_eo_query))
        assert rep["checked"] == 2
        assert rep["skipped_dp"] == 1 and rep["skipped_other"] == 0
        assert "TD_JC_ALL_EOJC_LIST" not in plugins   # EOJC 深分页已根除

    def test_unchanged_card_not_relogged(self, json_store, fake_amro_cards, monkeypatch):
        monkeypatch.setattr(amro_sync.amro.time, "monotonic", lambda: 1e9)
        monkeypatch.setattr(amro_sync.amro.time, "sleep", lambda s: None)
        r = json_store.add("CSCA320-256652-01-1-X", "检查救生衣", "电子", "RST", "")
        json_store.update(r["id"], write_date="2026-08-01 09:00:00")   # 已是最新
        logs_before = len(json_store.get_version_logs())
        rep = _run(amro_sync.full_version_check(json_store, None, {}, fetch=fake_amro_cards))
        assert rep["revised"] == []
        assert len(json_store.get_version_logs()) == logs_before   # 不重复记版本日志

    def test_same_date_different_time_not_relogged(self, json_store, fake_amro_cards, monkeypatch):
        """日期部分比对：界面 date 只存 YYYY-MM-DD，AMRO 同日不同时间不再误报版本变动。"""
        monkeypatch.setattr(amro_sync.amro.time, "monotonic", lambda: 1e9)
        monkeypatch.setattr(amro_sync.amro.time, "sleep", lambda s: None)
        r = json_store.add("CSCA320-256652-01-1-X", "检查救生衣", "电子", "RST", "")
        json_store.update(r["id"], write_date="2026-08-01")   # 手动录入仅日期
        logs_before = len(json_store.get_version_logs())
        rep = _run(amro_sync.full_version_check(json_store, None, {}, fetch=fake_amro_cards))
        assert rep["revised"] == []
        assert len(json_store.get_version_logs()) == logs_before

        async def fetch_revised(client, cookies, plugin, base_form, **kw):  # 真正跨日期改版
            if plugin == "TD_JC_SMJC_LIST":
                return [_jcrow("CSCA320-256652-01-1-X", "2026-08-05 09:00:00")]
            return []
        rep2 = _run(amro_sync.full_version_check(json_store, None, {}, fetch=fetch_revised))
        assert len(rep2["revised"]) == 1
        assert json_store.get(r["id"])["write_date"] == "2026-08-05 09:00:00"


    def test_dp_cards_skipped(self, json_store, fake_amro_cards, monkeypatch):
        """DP 开头工卡（DP 项目）不在 AMRO 清单体系内：全库检查跳过不比对、不报作废。"""
        monkeypatch.setattr(amro_sync.amro.time, "monotonic", lambda: 1e9)
        monkeypatch.setattr(amro_sync.amro.time, "sleep", lambda s: None)
        r = json_store.add("DP1000000739", "DP项目卡", "机体", "", "")
        rep = _run(amro_sync.full_version_check(json_store, None, {}, fetch=fake_amro_cards))
        assert all(c["task_code"] != "DP1000000739"
                   for c in rep["revised"] + rep["cancelled"])
        assert json_store.get(r["id"]) is not None


class TestVersionReportExcel:
    def test_ymd_date(self):
        assert amro_sync._ymd_date("20260901_143025") == "2026-09-01"
        assert amro_sync._ymd_date("") == ""
        assert amro_sync._ymd_date("bad") == ""

    def test_build_package_label_unifies_display_and_report(self):
        """build_package_label 统一展示/报告标识；with_date 控制是否附加点分日期。"""
        pkg = {"aircraft_info": {"reg": "B-1234", "description": "46A", "date": "2026-09-05"}}
        assert amro_sync.build_package_label(pkg) == "B-1234 46A"
        assert amro_sync.build_package_label(pkg, with_date=True) == "B-1234 46A 2026.09.05"

    def test_report_excel_reminder_template_layout(self):
        """改版清单以专用模板输出：标题含「检查日期」、单单元格五段、第三段按类型着色、保留绿底。"""
        buf = amro_sync.build_version_report_excel({
            "revised": [
                {"task_code": "C-1", "task_name": "卡一", "category": "电子",
                 "old_wd": "2026-07-01 09:00:00", "new_wd": "2026-08-01 09:00:00"},
            ],
            "new_added": [
                {"task_code": "C-2", "task_name": "卡二", "category": "发动机",
                 "old_wd": "", "new_wd": "2026-08-01 09:00:00"},
            ],
            "cancelled": [
                {"task_code": "C-3", "task_name": "卡三", "category": "机体"},
                {"task_code": "C-4", "task_name": "特检卡", "category": "特检"},
            ],
        }, title_label="B-1234 46A 2026.09.05", finished_date="2026.09.01")
        wb = openpyxl.load_workbook(io.BytesIO(buf))
        assert wb.sheetnames == ["改版清单"]
        ws = wb["改版清单"]
        assert ws["A1"].value == "工卡改版清单（B-1234 46A 2026.09.05）检查日期2026.09.01"
        assert (ws["A2"].value, ws["B2"].value, ws["C2"].value) == ("电子", "发动机", "机体")
        assert ws["A2"].fill.start_color.rgb == "FF00703C"   # 表头深绿白字样式保留
        a3 = ws["A3"]   # 电子列：改版卡一，单单元格五段（空值也保留标签行）
        assert a3.value == "C-1\n卡一\n2026-07-01→2026-08-01\n改版原因：\n修订内容："
        assert a3.fill.start_color.rgb == "FFAAD296"         # 保留原绿底
        assert ws["B3"].value == "C-2\n卡二\n新增 2026-08-01\n改版原因：\n修订内容："  # 新增
        assert ws["B3"].fill.start_color.rgb == "FFC8DCB4"
        c3 = ws["C3"]   # 机体列：作废卡三
        assert c3.value == "C-3\n卡三\n作废\n改版原因：\n修订内容："
        assert ws["D2"].value is None and ws["D3"].value is None   # 特检不输出
        assert sorted(str(r) for r in ws.merged_cells.ranges) == ["A1:C1"]   # 仅标题合并
        assert ws["A5"].value is None and ws["B5"].value is None and ws["C5"].value is None

    def test_report_excel_third_line_color_by_type(self, tmp_path):
        """改版清单：单元格仅第三行（标记行）着色，工卡号/名称保持黑字；
        第三行按类型配色：新增=红、改版=蓝、作废=黑。"""
        buf = amro_sync.build_version_report_excel({
            "revised": [
                {"task_code": "R-1", "task_name": "改版卡", "category": "电子",
                 "old_wd": "2026-07-01", "new_wd": "2026-08-01 09:00:00"},
            ],
            "new_added": [
                {"task_code": "N-1", "task_name": "新增卡", "category": "机体",
                 "old_wd": "", "new_wd": "2026-09-01 10:00:00"},
            ],
            "cancelled": [
                {"task_code": "X-1", "task_name": "作废卡", "category": "发动机"},
            ],
        })
        p = tmp_path / "rt_red.xlsx"
        p.write_bytes(buf)
        with zipfile.ZipFile(p) as z:
            xml = z.read("xl/worksheets/sheet1.xml").decode("utf-8", "ignore")

        def runs():
            for m in re.finditer(r"<r>(.*?)</r>", xml, re.DOTALL):
                r = m.group(1)
                t = re.search(r"<t[^>]*>(.*?)</t>", r, re.DOTALL)
                c = re.search(r'<color rgb="([0-9A-Fa-f]+)"', r)
                yield (t.group(1) if t else "", c.group(1).upper() if c else None)

        rs = list(runs())
        red = [t for t, col in rs if col == "FFFF0000"]
        blue = [t for t, col in rs if col == "FF0000FF"]
        black = [t for t, col in rs if col == "FF000000"]
        # 第三行（标记行）按类型着色：新增=红、改版=蓝、作废=黑
        assert any(t.startswith("新增") for t in red), "新增标记应为红"
        assert any("→" in t for t in blue), "改版标记应为蓝"
        assert any(t.rstrip("\r\n") == "作废" for t in black), "作废标记应为黑"
        # 工卡号 / 名称行保持黑字（换行符随文本段，末尾含 \n）
        black_s = {t.rstrip("\r\n") for t in black}
        assert {"R-1", "N-1", "X-1"}.issubset(black_s), "工卡号应为黑字"
        assert any("改版卡" in t for t in black) and any("新增卡" in t for t in black)

    def test_report_excel_line_break_survives_xml(self, tmp_path):
        """改版清单五段换行必须带 xml:space="preserve"（否则 Excel/WPS 裁掉纯空白节点导致不换行）。"""
        buf = amro_sync.build_version_report_excel({
            "revised": [
                {"task_code": "C-1", "task_name": "卡一", "category": "电子",
                 "old_wd": "2026-07-01", "new_wd": "2026-08-01"},
            ],
            "new_added": [], "cancelled": [],
        })
        p = tmp_path / "rt_break.xlsx"
        p.write_bytes(buf)
        with zipfile.ZipFile(p) as z:
            xml = z.read("xl/worksheets/sheet1.xml").decode("utf-8", "ignore")
        # 换行所在文本节点必须带 preserve，且换行附着在非空白文本末尾
        assert 'xml:space="preserve"' in xml, "换行文本节点缺少 preserve 属性"
        assert re.search(r'<t xml:space="preserve">C-1\s*</t>', xml), "工卡号段未携带换行"
        assert not re.search(r"<r>\s*<t>\s*\r?\n\s*</t>\s*</r>", xml), "存在纯空白换行段（会被裁掉）"
        # 单元格值仍可读回五段
        wb = openpyxl.load_workbook(io.BytesIO(buf))
        assert str(wb["改版清单"]["A3"].value) == (
            "C-1\n卡一\n2026-07-01→2026-08-01\n改版原因：\n修订内容：")

    def test_report_excel_row_height_fits_long_name(self, tmp_path):
        """长工卡名行高按内容行数计算，不因固定 42pt 被裁切；水平对齐保留模板值。"""
        long_name = "很长的工卡名称" * 8   # 56 字 ≈ 3 行
        buf = amro_sync.build_version_report_excel({
            "revised": [
                {"task_code": "C-1", "task_name": long_name, "category": "电子",
                 "old_wd": "2026-07-01", "new_wd": "2026-08-01"},
            ],
            "new_added": [], "cancelled": [],
        })
        wb = openpyxl.load_workbook(io.BytesIO(buf))
        ws = wb["改版清单"]
        # 工卡号 1 行 + 名称 3 行 + 标记 1 行 = 5 行 → 高度不低于 75
        assert ws.row_dimensions[3].height >= 75
        assert ws["A3"].alignment.wrap_text is True
        assert ws["A3"].alignment.horizontal == "center"   # 模板水平对齐未被替换掉


class TestCheckCardsAgainstAmro:
    """包级版本检查（工作包行级查询）：条目含 task_name/category，无 new_by_category"""

    def test_dp_codes_excluded(self, json_store, monkeypatch):
        """DP 开头工卡不参与包级版本检查：不发查询、不误报作废。"""
        json_store.add("DP1000000739", "DP项目卡", "机体", "", "")
        json_store.add("EOJC-A320-57-2025-002-B", "旧卡", "机体", "EO", "")
        calls = []

        async def query(client, cookies, plugin, form, **kw):
            calls.append((plugin, dict(form)))
            return {"code": 200, "data": []}   # EO 已发布清单按卡号查无

        rep = _run(amro_sync.check_cards_against_amro(
            json_store, None, {}, ["DP1000000739", "EOJC-A320-57-2025-002-B"], query=query))
        # DP 不发任何查询；EO 只走 EOJC 列表按卡号查（先机队/已发布过滤）；查无 → 待确认作废候选
        assert [p for p, _ in calls] == ["TD_JC_ALL_EOJC_LIST"]
        f = calls[0][1]
        assert f["jcNo"] == "EOJC-A320-57-2025-002-B"
        assert f["fleet"] == "A320"
        assert f["status"] == "ISSUED" and f["jcStatus"] == "Y"
        assert all("DP1000000739" not in str(x) for _, x in calls)
        assert [c["task_code"] for c in rep["cancelled"]] == ["EOJC-A320-57-2025-002-B"]
        assert all(c["task_code"] != "DP1000000739"
                   for c in rep["revised"] + rep["cancelled"])

    def test_revised_and_cancelled_with_fields(self, json_store, fake_amro_cards, monkeypatch):
        monkeypatch.setattr(amro_sync.amro.time, "monotonic", lambda: 1e9)
        monkeypatch.setattr(amro_sync.amro.time, "sleep", lambda s: None)
        r_csca = json_store.add("CSCA320-256652-01-1-X", "检查救生衣", "电子", "RST")
        json_store.update(r_csca["id"], write_date="2026-07-01 09:00:00")
        json_store.add("EOJC-A320-57-2025-002-B", "旧卡", "机体", "EO", "")

        async def query(client, cookies, plugin, form, **kw):   # EO 列表按卡号查
            if form.get("jcNo") == "EOJC-A320-99-2026-999-Z":
                return {"code": 200, "data": [{"JC_NO": "EOJC-A320-99-2026-999-Z",
                                               "WRITE_DATE": "2026-07-20 08:00:00"}]}
            return {"code": 200, "data": []}   # 57-2025-002-B 已发布清单查无 → 待确认作废候选

        rep = _run(amro_sync.check_cards_against_amro(
            json_store, None, {},
            ["CSCA320-256652-01-1-X", "EOJC-A320-57-2025-002-B",
             "EOJC-A320-99-2026-999-Z"],   # 库内无此卡（AMRO 有）→ 跳过
            fetch=fake_amro_cards, query=query))
        assert "new_by_category" not in rep
        rev = rep["revised"][0]
        assert rev["task_code"] == "CSCA320-256652-01-1-X"
        assert rev["task_name"] == "检查救生衣" and rev["category"] == "电子"
        can = rep["cancelled"][0]
        assert can["task_code"] == "EOJC-A320-57-2025-002-B"
        assert can["task_name"] == "旧卡" and can["category"] == "机体"
        codes = {r["task_code"] for r in rep["revised"] + rep["cancelled"]}
        assert "EOJC-A320-99-2026-999-Z" not in codes

    def test_cancelled_marked_in_main_store(self, json_store, monkeypatch):
        """包级检查作废 → 报告待确认（不自动标记）；checked = 工作包内去重卡号数（DP 排除）。"""
        json_store.add("EOJC-A320-57-2025-002-B", "旧卡", "机体", "EO", "")

        async def query(client, cookies, plugin, form, **kw):
            return {"code": 200, "data": []}   # EO 已发布清单查无 → 待人工确认

        rep = _run(amro_sync.check_cards_against_amro(
            json_store, None, {}, ["EOJC-A320-57-2025-002-B", "DP1000000739"],
            query=query))
        assert [c["task_code"] for c in rep["cancelled"]] == ["EOJC-A320-57-2025-002-B"]
        assert rep["checked"] == 1
        assert rep["skipped_dp"] == 1 and rep["skipped_other"] == 0
        assert rep["skipped_total"] == 1
        card = json_store.find_by_code("EOJC-A320-57-2025-002-B")
        assert card is not None                       # 主库同 id 保留
        assert card["cancelled"] is False             # 不自动作废，待人工确认


class TestVersionSummaryText:
    def test_base_format(self):
        """基础摘要：改版/新增/作废按专业细分（零值省略）+ 检查总数 + 未检查说明。"""
        revised = [{"category": "发动机"}, {"category": "发动机"}, {"category": "机体"}]
        new_added = [{"category": "电子"}]
        cancelled = [{"category": "特检"}]
        assert amro_sync._version_summary(revised, new_added, cancelled, 30) == (
            "改版 3 张（发动机 2、机体 1），新增 1 张（电子 1），"
            "作废 1 张（特检 1），检查总数 30 张")

    def test_zero_buckets_and_categories_omitted(self):
        """为 0 的桶与专业省略；全零仅输出检查总数。"""
        revised = [{"category": "机体"}, {"category": "其他"}]
        assert amro_sync._version_summary(revised, [], [], 12) == \
            "改版 2 张（机体 1、其他 1），检查总数 12 张"
        assert amro_sync._version_summary([], [], [], 30) == "检查总数 30 张"

    def test_with_unchecked_note(self):
        """未检查说明由 _unchecked_note 产出，拼在检查总数之后。"""
        note = amro_sync._unchecked_note(2, 3)
        assert amro_sync._version_summary([], [], [], 10, note) == \
            "检查总数 10 张，未检查 5 张（DP 项目 2 张、其他工卡 3 张）"

    def test_unchecked_note_variants(self):
        """未检查说明：无跳过返回空串；为零的分类不出现。"""
        assert amro_sync._unchecked_note(0, 0) == ""
        assert amro_sync._unchecked_note(0, 0, 0) == ""
        assert amro_sync._unchecked_note(2, 0) == "未检查 2 张（DP 项目 2 张）"
        assert amro_sync._unchecked_note(0, 3) == "未检查 3 张（其他工卡 3 张）"
        assert amro_sync._unchecked_note(1, 3, 2) == \
            "未检查 6 张（DP 项目 1 张、其他工卡 3 张、未录入主库 2 张）"
        assert amro_sync._unchecked_note(0, 0, 0, 2) == "未检查 2 张（已作废 2 张）"

    def test_full_check_skipped_classification(self, json_store, fake_amro_cards,
                                                fake_eo_query, monkeypatch):
        """全量未检查分类：DP 项目与其他工卡（非四家族前缀）分别计数。"""
        monkeypatch.setattr(amro_sync.amro.time, "monotonic", lambda: 1e9)
        monkeypatch.setattr(amro_sync.amro.time, "sleep", lambda s: None)
        json_store.add("CSCA320-256652-01-1-X", "检查救生衣", "电子", "RST", "")
        json_store.add("DP1000000739", "DP项目卡", "机体", "", "")
        json_store.add("NRC-A320-001", "非家族卡", "特检", "", "")
        rep = _run(amro_sync.full_version_check(json_store, None, {},
                                                fetch=fake_amro_cards,
                                                query=fake_eo_query))
        assert rep["checked"] == 1
        assert rep["skipped_dp"] == 1 and rep["skipped_other"] == 1
        assert rep["skipped_total"] == 2

    def test_package_check_skipped_classification(self, json_store, fake_amro_cards,
                                                   fake_eo_query, monkeypatch):
        """逐包未检查四分类：DP / 其他 / 未录入主库 / 已作废；checked=实际比对数。"""
        monkeypatch.setattr(amro_sync.amro.time, "monotonic", lambda: 1e9)
        monkeypatch.setattr(amro_sync.amro.time, "sleep", lambda s: None)
        json_store.add("CSCA320-256652-01-1-X", "检查救生衣", "电子", "RST", "")
        dead = json_store.add("CSCA320-777777-01-1-X", "库内已作废卡", "机体", "", "")
        json_store.mark_cancelled(dead["id"], source="full_version", set_name="")
        codes = ["CSCA320-256652-01-1-X", "DP1000000739",
                 "NRC-A320-001", "EOJC-A320-31-2026-007-A",   # EO 在库外 → 未录入主库
                 "CSCA320-777777-01-1-X"]                      # 库内已作废 → 已作废
        rep = _run(amro_sync.check_cards_against_amro(
            json_store, None, {}, codes, fetch=fake_amro_cards, query=fake_eo_query))
        assert rep["checked"] == 1
        assert rep["skipped_dp"] == 1 and rep["skipped_other"] == 1
        assert rep["skipped_not_in_store"] == 1
        assert rep["skipped_cancelled"] == 1
        assert rep["skipped_total"] == 4


class TestVersionPullSplit:
    """v3.6.0 版本查询提速：SMJC/EOJC 机队筛选 + 例行卡包跳过 EOJC 深分页 + EO 逐卡直查"""

    def test_pull_smjc_versions_fleet_filter(self, monkeypatch):
        """SMJC 表单带 fleet=A320（2026-09-01 实测 1319→745）；EOJC 深分页已移除。"""
        seen = {}

        async def fetch(client, cookies, plugin, base_form, **kw):
            seen[plugin] = dict(base_form)
            return [_jcrow("CSCA320-256652-01-1-X", "2026-08-01 09:00:00")]

        rows = _run(amro_sync._pull_smjc_versions(None, {}, fetch=fetch))
        assert seen == {"TD_JC_SMJC_LIST": {"status": "ISSUED", "jcStatus": "Y",
                                            "rows": 500, "fleet": "A320"}}
        assert list(rows) == ["CSCA320-256652-01-1-X"]

    def test_get_entity_by_jcno_returns_row_or_none(self, monkeypatch):
        """实体端点：data 单对象 → 行 dict；空 data → None。"""
        seen = {}

        async def query(client, cookies, plugin, form, **kw):
            seen[plugin] = dict(form)
            if form.get("jcno") == "HAS":
                return {"code": 200, "data": {"JC_NO": "HAS", "WRITE_DATE": "2026-08-01 09:00:00"}}
            return {"code": 200, "data": {}}

        row = _run(amro_sync._get_entity_by_jcno(None, {}, "HAS", query=query))
        assert row == {"JC_NO": "HAS", "WRITE_DATE": "2026-08-01 09:00:00"}
        assert seen == {"TD_JC_ALL_GET_ENTITY_BY_JCNO": {"jcno": "HAS"}}
        assert _run(amro_sync._get_entity_by_jcno(None, {}, "MISS", query=query)) is None

    def test_csca_only_package_skips_eojc(self, json_store, monkeypatch):
        """包内全为定检例行卡（CSCA 前缀）→ 只拉 SMJC，跳过 EOJC 深分页（秒级返回）。"""
        monkeypatch.setattr(amro_sync.amro.time, "monotonic", lambda: 1e9)
        monkeypatch.setattr(amro_sync.amro.time, "sleep", lambda s: None)
        r_csca = json_store.add("CSCA320-256652-01-1-X", "检查救生衣", "电子", "RST")
        json_store.update(r_csca["id"], write_date="2026-07-01 09:00:00")
        called = []

        async def fetch(client, cookies, plugin, base_form, **kw):
            called.append(plugin)
            if plugin == "TD_JC_SMJC_LIST":
                return [_jcrow("CSCA320-256652-01-1-X", "2026-08-01 09:00:00")]
            return []

        rep = _run(amro_sync.check_cards_against_amro(
            json_store, None, {}, ["CSCA320-256652-01-1-X"], fetch=fetch))
        assert called == ["TD_JC_SMJC_LIST"]
        assert len(rep["revised"]) == 1

    def test_eo_package_queries_eojc_list_with_filters(self, json_store, monkeypatch):
        """含 EO 卡 → 只走 EOJC 列表按卡号查：先 fleet=A320、再 status=ISSUED(+jcStatus=Y)、再 jcNo。

        正常返回恰好 1 条有效记录（带 SUPPLE_INFO/REV_REASON）→ 用它比对；
        不回退实体、不按状态自行挑行。
        """
        monkeypatch.setattr(amro_sync.amro.time, "monotonic", lambda: 1e9)
        monkeypatch.setattr(amro_sync.amro.time, "sleep", lambda s: None)
        r_eo = json_store.add("EOJC-A320-31-2026-007-A", "改装卡", "电子", "EO")
        json_store.update(r_eo["id"], write_date="2026-07-01 09:00:00")
        fetched, queried = [], []

        async def fetch(client, cookies, plugin, base_form, **kw):
            fetched.append((plugin, dict(base_form)))
            if plugin == "TD_JC_SMJC_LIST":
                return [_jcrow("CSCA320-256652-01-1-X", "2026-08-01 09:00:00")]
            return []

        async def query(client, cookies, plugin, form, **kw):
            queried.append((plugin, dict(form)))
            assert plugin == "TD_JC_ALL_EOJC_LIST"
            # 模糊命中一条别的卡；精确匹配该卡后只剩 1 条有效记录
            return {"code": 200, "data": [
                {"JC_NO": "EOJC-A320-31-2026-007-B", "WRITE_DATE": "2020-01-01 00:00:00",
                 "SUPPLE_INFO": "别的卡"},
                {"JC_NO": "EOJC-A320-31-2026-007-A", "WRITE_DATE": "2026-07-15 14:00:00",
                 "SUPPLE_INFO": "补充信息：优化步骤", "REV_REASON": "EO改版"},
            ]}

        rep = _run(amro_sync.check_cards_against_amro(
            json_store, None, {},
            ["CSCA320-256652-01-1-X", "EOJC-A320-31-2026-007-A"],
            fetch=fetch, query=query))
        assert [p for p, _ in fetched] == ["TD_JC_SMJC_LIST"]          # 无 EOJC 全量拉取
        assert [p for p, _ in queried] == ["TD_JC_ALL_EOJC_LIST"]     # EO 只走列表按卡号查
        form = queried[0][1]
        assert form["jcNo"] == "EOJC-A320-31-2026-007-A"
        assert form["fleet"] == "A320"
        assert form["status"] == "ISSUED" and form["jcStatus"] == "Y"
        assert [r["task_code"] for r in rep["revised"]] == ["EOJC-A320-31-2026-007-A"]
        rev = rep["revised"][0]
        assert rev["revision_reason"] == "EO改版"
        assert rev["revision_content"] == "补充信息：优化步骤"
        assert rev["old_wd"] == "2026-07-01 09:00:00"
        assert rev["new_wd"] == "2026-07-15 14:00:00"
        card = json_store.find_by_code("EOJC-A320-31-2026-007-A")
        assert card["write_date"] == "2026-07-15 14:00:00"
        assert card["revision_reason"] == "EO改版"
        assert card["revision_content"] == "补充信息：优化步骤"

    def test_eo_not_found_is_cancelled_candidate_without_fallback(self, json_store):
        """EO 已发布清单按卡号查无（0 条）→ 进待确认作废；不再回退实体接口。"""
        r_eo = json_store.add("EOJC-A320-31-2026-008-A", "卡", "电子", "EO")
        json_store.update(r_eo["id"], write_date="2026-07-01")
        calls = []

        async def query(client, cookies, plugin, form, **kw):
            calls.append(plugin)
            return {"code": 200, "data": []}

        rep = _run(amro_sync.check_cards_against_amro(
            json_store, None, {}, ["EOJC-A320-31-2026-008-A"], query=query))
        assert calls == ["TD_JC_ALL_EOJC_LIST"]      # 不再调用实体接口
        assert [c["task_code"] for c in rep["cancelled"]] == ["EOJC-A320-31-2026-008-A"]
        assert rep["revised"] == []
        # 待人工确认作废：不自动作废
        assert json_store.find_by_code("EOJC-A320-31-2026-008-A")["cancelled"] is False


class TestStrictFailures:
    """正常流程失败一律整体失败（VersionCheckError）：不换源、不写库、不取近似数据。"""

    def _prep_cards(self, json_store):
        cards = {}
        for code, cat, wd in (("CSCA320-256652-01-1-X", "电子", "2026-07-01 09:00:00"),
                              ("EOJC-A320-31-2026-009-A", "电子", "2026-07-01 09:00:00")):
            c = json_store.add(code, "卡", cat, "RST")
            json_store.update(c["id"], write_date=wd, revision_reason="旧原因", revision_content="旧内容")
            cards[code] = c
        return cards

    def _assert_unchanged(self, json_store, cards):
        for code in cards:
            now = json_store.find_by_code(code)
            assert now["write_date"] == "2026-07-01 09:00:00"
            assert now["revision_reason"] == "旧原因" and now["revision_content"] == "旧内容"
            assert now.get("cancelled") is False

    def test_eo_query_error_raises_and_no_fallback(self, json_store):
        cards = self._prep_cards(json_store)
        calls = []

        async def query(client, cookies, plugin, form, **kw):
            calls.append(plugin)
            raise RuntimeError("AMRO 接口 code=500, msg=boom")

        with pytest.raises(amro_sync.VersionCheckError) as exc:
            _run(amro_sync.check_cards_against_amro(
                json_store, None, {}, ["EOJC-A320-31-2026-009-A"], query=query))
        msg = str(exc.value)
        assert "EOJC-A320-31-2026-009-A" in msg and "TD_JC_ALL_EOJC_LIST" in msg
        assert "未更新任何工卡" in msg and "未生成改版清单" in msg
        assert calls == ["TD_JC_ALL_EOJC_LIST"]       # 不回退实体、不追加任何查询
        self._assert_unchanged(json_store, cards)

    def test_eo_multiple_rows_raises(self, json_store):
        self._prep_cards(json_store)

        async def query(client, cookies, plugin, form, **kw):
            return {"code": 200, "data": [
                {"JC_NO": "EOJC-A320-31-2026-009-A", "WRITE_DATE": "2026-08-01 09:00:00"},
                {"JC_NO": "EOJC-A320-31-2026-009-A", "WRITE_DATE": "2026-08-02 09:00:00"},
            ]}

        with pytest.raises(amro_sync.VersionCheckError) as exc:
            _run(amro_sync.check_cards_against_amro(
                json_store, None, {}, ["EOJC-A320-31-2026-009-A"], query=query))
        assert "返回 2 条（预期 1 条）" in str(exc.value)

    def test_eo_bad_payload_raises(self, json_store):
        self._prep_cards(json_store)

        async def query(client, cookies, plugin, form, **kw):
            return {"code": 200, "data": {"JC_NO": "EOJC-A320-31-2026-009-A"}}   # 不是列表

        with pytest.raises(amro_sync.VersionCheckError) as exc:
            _run(amro_sync.check_cards_against_amro(
                json_store, None, {}, ["EOJC-A320-31-2026-009-A"], query=query))
        assert "返回结构异常" in str(exc.value)

    def test_full_pull_failure_raises_for_each_family(self, json_store, monkeypatch):
        monkeypatch.setattr(amro_sync.amro.time, "monotonic", lambda: 1e9)
        monkeypatch.setattr(amro_sync.amro.time, "sleep", lambda s: None)
        for code, plugin, stage in (
            ("CSCA320-256652-01-1-X", "TD_JC_SMJC_LIST", "拉取定检工卡清单"),
            ("FLA-A320-1001-1", "TD_JC_NRCJC_LIST", "拉取飞机维护工卡清单"),
            ("QECJC-A320-1001-1", "TD_JC_ALL_QECJC_LIST", "拉取 QEC/ER 工卡清单"),
        ):
            store = json_store
            c = store.add(code, "卡", "电子", "X")
            store.update(c["id"], write_date="2026-07-01 09:00:00",
                         revision_reason="旧原因", revision_content="旧内容")
            calls = []

            async def fetch(client, cookies, p, base_form, _calls=calls, **kw):
                _calls.append((p, dict(base_form)))
                raise RuntimeError("AMRO 全量拉取失败（瞬态）")

            async def query(client, cookies, p, form, **kw):
                raise AssertionError("不应调用逐卡/实体接口")

            with pytest.raises(amro_sync.VersionCheckError) as exc:
                _run(amro_sync.check_cards_against_amro(
                    store, None, {}, [code], fetch=fetch, query=query))
            msg = str(exc.value)
            assert stage in msg and plugin in msg and "未更新任何工卡" in msg
            forms = calls[0][1]
            assert forms["fleet"] == "A320" and forms["status"] == "ISSUED"
            now = store.find_by_code(code)
            assert now["write_date"] == "2026-07-01 09:00:00"
            assert now["revision_reason"] == "旧原因" and now["revision_content"] == "旧内容"
            assert now["cancelled"] is False

    def test_missing_write_date_raises(self, json_store):
        self._prep_cards(json_store)

        async def query(client, cookies, plugin, form, **kw):
            return {"code": 200, "data": [{"JC_NO": "EOJC-A320-31-2026-009-A",
                                           "WRITE_DATE": "", "SUPPLE_INFO": "x"}]}

        with pytest.raises(amro_sync.VersionCheckError) as exc:
            _run(amro_sync.check_cards_against_amro(
                json_store, None, {}, ["EOJC-A320-31-2026-009-A"], query=query))
        assert "WRITE_DATE" in str(exc.value) and "EOJC-A320-31-2026-009-A" in str(exc.value)

    def test_session_expired_is_not_swallowed(self, json_store):
        self._prep_cards(json_store)

        async def query(client, cookies, plugin, form, **kw):
            raise amro_sync.amro.AmroSessionExpired("登录已失效（可能被其他登录挤掉）")

        with pytest.raises(amro_sync.amro.AmroSessionExpired):
            _run(amro_sync.check_cards_against_amro(
                json_store, None, {}, ["EOJC-A320-31-2026-009-A"], query=query))


class TestFamilyOf:
    def test_four_families(self):
        assert amro_sync._family_of("CSCA320-256652-01-1-X") == "CSC"
        assert amro_sync._family_of("FLA-A320-1001-1") == "FLA"
        assert amro_sync._family_of("EOJC-A320-31-2026-007-A") == "EO"
        assert amro_sync._family_of("QECJC-A320-1001-1") == "QEC"
        assert amro_sync._family_of("ERJC-A320-1001-1") == "QEC"

    def test_out_of_scope(self):
        assert amro_sync._family_of("DP1000000739") == ""
        assert amro_sync._family_of("NRC12345") == ""
        assert amro_sync._family_of("LS123") == ""
        assert amro_sync._family_of("") == ""
        assert amro_sync._is_in_scope("NRC12345") is False
        assert amro_sync._is_in_scope("CSCA320-256652-01-1-X") is True


class TestPullAmroFamily:
    def test_prefix_filter_and_fleet(self, monkeypatch):
        """全量拉取按前缀过滤（邻族不并入）+ 透传 fleet=A320。"""
        seen = {}

        async def fetch(client, cookies, plugin, base_form, **kw):
            seen[plugin] = dict(base_form)
            return [
                _jcrow("FLA-A320-1001-1", "2026-08-01 09:00:00"),
                _jcrow("CSCA320-256652-01-1-X", "2026-08-01 09:00:00"),  # 邻族应被过滤
            ]

        rows = _run(amro_sync._pull_amro_family(
            None, {}, "TD_JC_NRCJC_LIST",
            {"rows": 500, "fleet": "A320"}, ("FLA",), fetch=fetch))
        assert seen["TD_JC_NRCJC_LIST"] == {"rows": 500, "fleet": "A320"}
        assert list(rows) == ["FLA-A320-1001-1"]


class TestCollectFourFamilies:
    def test_qec_full_pull_via_qecjc_list(self, json_store, monkeypatch):
        """QEC/ER（QECJC*/ERJC*）走专用 TD_JC_ALL_QECJC_LIST 全量拉（fleet=A320），不逐卡。"""
        monkeypatch.setattr(amro_sync.amro.time, "monotonic", lambda: 1e9)
        monkeypatch.setattr(amro_sync.amro.time, "sleep", lambda s: None)
        r1 = json_store.add("QECJC-A320-1001-1", "卡", "机体", "QEC", "")
        json_store.update(r1["id"], write_date="2026-07-01 09:00:00")
        r2 = json_store.add("ERJC-A320-1001-1", "卡", "机体", "QEC", "")
        json_store.update(r2["id"], write_date="2026-07-01 09:00:00")
        fetched, queried = [], []

        async def fetch(client, cookies, plugin, base_form, **kw):
            fetched.append((plugin, dict(base_form)))
            if plugin == "TD_JC_ALL_QECJC_LIST":
                return [_jcrow("QECJC-A320-1001-1", "2026-08-01 09:00:00"),
                        _jcrow("ERJC-A320-1001-1", "2026-08-02 09:00:00")]
            return []

        async def query(client, cookies, plugin, form, **kw):
            queried.append(plugin)
            return {"code": 200, "data": {}}

        rep = _run(amro_sync.check_cards_against_amro(
            json_store, None, {}, ["QECJC-A320-1001-1", "ERJC-A320-1001-1"],
            fetch=fetch, query=query))
        assert [p for p, _ in fetched] == ["TD_JC_ALL_QECJC_LIST"]
        assert queried == []   # 不逐卡
        assert {r["task_code"] for r in rep["revised"]} == {"QECJC-A320-1001-1", "ERJC-A320-1001-1"}

    def test_fla_full_pull_via_nrcjc_list_when_confirmed(self, json_store, monkeypatch):
        """FLA 端点已确认加入白名单后，走 TD_JC_NRCJC_LIST 全量拉；不逐卡。"""
        monkeypatch.setattr(amro_sync.amro.time, "monotonic", lambda: 1e9)
        monkeypatch.setattr(amro_sync.amro.time, "sleep", lambda s: None)
        r = json_store.add("FLA-A320-1001-1", "卡", "机体", "FLA", "")
        json_store.update(r["id"], write_date="2026-07-01 09:00:00")
        fetched, queried = [], []

        async def fetch(client, cookies, plugin, base_form, **kw):
            fetched.append((plugin, dict(base_form)))
            if plugin == "TD_JC_NRCJC_LIST":
                return [_jcrow("FLA-A320-1001-1", "2026-08-01 09:00:00")]
            return []

        async def query(client, cookies, plugin, form, **kw):
            queried.append((plugin, dict(form)))
            return {"code": 200, "data": {}}

        rep = _run(amro_sync.check_cards_against_amro(
            json_store, None, {}, ["FLA-A320-1001-1"], fetch=fetch, query=query))
        assert [p for p, _ in fetched] == ["TD_JC_NRCJC_LIST"]
        assert queried == []   # 不逐卡
        assert [r["task_code"] for r in rep["revised"]] == ["FLA-A320-1001-1"]

    def test_fla_whitelist_missing_raises(self, json_store, monkeypatch):
        """FLA 端点未在只读白名单（配置错误）→ 整体失败；不再静默逐卡、不调用实体。"""
        monkeypatch.setattr(amro_sync.amro.time, "monotonic", lambda: 1e9)
        monkeypatch.setattr(amro_sync.amro.time, "sleep", lambda s: None)
        monkeypatch.setattr(amro_sync.amro, "READONLY_PLUGINS",
                            amro_sync.amro.READONLY_PLUGINS - {"TD_JC_NRCJC_LIST"})
        r = json_store.add("FLA-A320-1001-1", "卡", "机体", "FLA", "")
        json_store.update(r["id"], write_date="2026-07-01 09:00:00")
        queried = []

        async def fetch(client, cookies, plugin, base_form, **kw):
            raise ValueError(f"端点 {plugin} 不在只读白名单，禁止调用")

        async def query(client, cookies, plugin, form, **kw):
            queried.append(plugin)
            return {"code": 200, "data": {}}

        with pytest.raises(amro_sync.VersionCheckError) as exc:
            _run(amro_sync.check_cards_against_amro(
                json_store, None, {}, ["FLA-A320-1001-1"], fetch=fetch, query=query))
        assert "拉取飞机维护工卡清单" in str(exc.value)
        assert queried == []      # 不逐卡、不查实体
        assert json_store.find_by_code("FLA-A320-1001-1")["write_date"] == "2026-07-01 09:00:00"

    def test_qec_full_pull_failure_raises_and_keeps_store(self, json_store, monkeypatch):
        """QEC/ER 全量拉取失败 → 整体失败（VersionCheckError），不逐卡、不改库。"""
        monkeypatch.setattr(amro_sync.amro.time, "monotonic", lambda: 1e9)
        monkeypatch.setattr(amro_sync.amro.time, "sleep", lambda s: None)
        r = json_store.add("QECJC-A320-1001-1", "卡", "机体", "QEC", "")
        json_store.update(r["id"], write_date="2026-07-01 09:00:00")
        fetched, queried = [], []

        async def fetch(client, cookies, plugin, base_form, **kw):
            fetched.append((plugin, dict(base_form)))
            raise RuntimeError("AMRO 全量拉取失败（瞬态）")

        async def query(client, cookies, plugin, form, **kw):
            queried.append(plugin)
            return {"code": 200, "data": []}

        with pytest.raises(amro_sync.VersionCheckError) as exc:
            _run(amro_sync.check_cards_against_amro(
                json_store, None, {}, ["QECJC-A320-1001-1"], fetch=fetch, query=query))
        assert "拉取 QEC/ER 工卡清单" in str(exc.value)
        assert [p for p, _ in fetched] == ["TD_JC_ALL_QECJC_LIST"]
        assert queried == []                    # 不逐卡、不查实体
        assert json_store.find_by_code("QECJC-A320-1001-1")["write_date"] == "2026-07-01 09:00:00"

    def test_out_of_scope_skipped_not_cancelled(self, json_store, monkeypatch):
        """非四家族卡（如 NRC/航线）全库检查跳过：不查、不误报作废、保留在主库。"""
        monkeypatch.setattr(amro_sync.amro.time, "monotonic", lambda: 1e9)
        monkeypatch.setattr(amro_sync.amro.time, "sleep", lambda s: None)
        r = json_store.add("NRC12345", "非四家族卡", "机体", "", "")

        async def fetch(client, cookies, plugin, base_form, **kw):
            return []

        rep = _run(amro_sync.full_version_check(json_store, None, {}, fetch=fetch))
        assert rep["checked"] == 0
        assert rep["cancelled"] == []
        assert json_store.get(r["id"]) is not None   # 保留在主库

    def test_package_out_of_scope_skipped(self, json_store, monkeypatch):
        """包内非四家族卡不参与版本检查：checked 不计入、不查、不报作废。"""
        monkeypatch.setattr(amro_sync.amro.time, "monotonic", lambda: 1e9)
        monkeypatch.setattr(amro_sync.amro.time, "sleep", lambda s: None)
        json_store.add("NRC12345", "非四家族卡", "机体", "", "")
        queried = []

        async def query(client, cookies, plugin, form, **kw):
            queried.append(form.get("jcno"))
            return {"code": 200, "data": {}}

        rep = _run(amro_sync.check_cards_against_amro(
            json_store, None, {}, ["NRC12345"], query=query))
        assert queried == []           # 非四家族不查
        assert rep["checked"] == 0
        assert rep["cancelled"] == []


class TestRevisionFields:
    """四族改版字段映射 + 版本检查写入改版原因/修订内容（2026-12-18 实测字段）。"""

    def test_rev_fields_by_family(self):
        f = amro_sync._rev_fields
        # 定检 CSC / 飞机维护 FLA：HIGHLIGHT = 修订内容；REV_REASON = 改版原因
        assert f("CSCA320-1", {"REV_REASON": "手册升版", "HIGHLIGHT": "更换滑油滤"}) == (
            "手册升版", "更换滑油滤")
        assert f("FLA320-05-51-14-200-803-A-X",
                 {"REV_REASON": " 优化 ", "HIGHLIGHT": " x\r\n"}) == ("优化", "x")
        # EO / QEC-ER：SUPPLE_INFO = 修订内容；HIGHLIGHT 不参与
        assert f("EOJC-A320-31-2026-007-A",
                 {"REV_REASON": "EO改版", "SUPPLE_INFO": "优化步骤", "HIGHLIGHT": "不该用"}) == (
            "EO改版", "优化步骤")
        assert f("QECJC-CFM56-5B-02",
                 {"REV_REASON": "优化工卡", "SUPPLE_INFO": "修订力矩值"}) == ("优化工卡", "修订力矩值")
        assert f("ERJC-V2500-A5-06",
                 {"REV_REASON": "修订有效性", "SUPPLE_INFO": "修订有效性"}) == ("修订有效性", "修订有效性")

    def test_rev_fields_empty_and_missing(self):
        f = amro_sync._rev_fields
        assert f("CSCA320-1", {"HIGHLIGHT": None, "REV_REASON": "   "}) == ("", "")
        assert f("EOJC-1", {}) == ("", "")
        assert f("CSCA320-1", None) == ("", "")
        # 严格单字段：不跨族借字段（CSC/FLA 不取 SUPPLE_INFO；EO/QEC 不取 HIGHLIGHT）
        assert f("CSCA320-1", {"HIGHLIGHT": "", "SUPPLE_INFO": "别的字段"}) == ("", "")
        assert f("FLA-A320-1", {"HIGHLIGHT": "", "SUPPLE_INFO": "别的字段"}) == ("", "")
        assert f("EOJC-A320-1", {"HIGHLIGHT": "不该取", "SUPPLE_INFO": ""}) == ("", "")
        assert f("QECJC-A320-1", {"HIGHLIGHT": "不该取", "SUPPLE_INFO": ""}) == ("", "")

    def test_rev_fields_inner_newline_and_crlf(self):
        reason, content = amro_sync._rev_fields(
            "CSCA320-1", {"HIGHLIGHT": "第一行\r\n第二行\r\n", "REV_REASON": "a\r\nb"})
        assert content == "第一行\n第二行"
        assert reason == "a\nb"

    def test_full_check_writes_revision_fields(self, json_store, monkeypatch):
        monkeypatch.setattr(amro_sync.amro.time, "monotonic", lambda: 1e9)
        monkeypatch.setattr(amro_sync.amro.time, "sleep", lambda s: None)
        r1 = json_store.add("CSCA320-256652-01-1-X", "改版卡", "电子", "RST")
        json_store.update(r1["id"], write_date="2026-07-01 09:00:00")
        r2 = json_store.add("CSCA320-256652-01-2-X", "未改卡", "电子", "RST")
        json_store.update(r2["id"], write_date="2026-08-01 09:00:00")
        json_store.add("CSCA320-256652-01-3-X", "新增卡", "电子", "RST")
        rows = [
            {"JC_NO": "CSCA320-256652-01-1-X", "WRITE_DATE": "2026-08-01 09:00:00",
             "HIGHLIGHT": "更换了滑油滤", "REV_REASON": "工卡优化"},
            {"JC_NO": "CSCA320-256652-01-2-X", "WRITE_DATE": "2026-08-01 10:00:00",
             "HIGHLIGHT": "旧修订", "REV_REASON": "旧原因"},
            {"JC_NO": "CSCA320-256652-01-3-X", "WRITE_DATE": "2026-08-01 09:00:00",
             "HIGHLIGHT": "新增说明", "REV_REASON": "新增原因"},
        ]

        async def fetch(client, cookies, plugin, base_form, **kw):
            return rows if plugin == "TD_JC_SMJC_LIST" else []

        rep = _run(amro_sync.full_version_check(json_store, None, {}, fetch=fetch))
        rev = rep["revised"][0]
        assert rev["task_code"] == "CSCA320-256652-01-1-X"
        assert rev["revision_reason"] == "工卡优化" and rev["revision_content"] == "更换了滑油滤"
        new = rep["new_added"][0]
        assert new["revision_reason"] == "新增原因" and new["revision_content"] == "新增说明"
        c1 = json_store.find_by_code("CSCA320-256652-01-1-X")
        assert c1["revision_reason"] == "工卡优化" and c1["revision_content"] == "更换了滑油滤"
        # 未变更卡：日期不动，但改版原因/修订内容同步为 AMRO 当前值
        c2 = json_store.find_by_code("CSCA320-256652-01-2-X")
        assert c2["write_date"] == "2026-08-01 09:00:00"
        assert c2["revision_reason"] == "旧原因" and c2["revision_content"] == "旧修订"
        c3 = json_store.find_by_code("CSCA320-256652-01-3-X")
        assert c3["revision_reason"] == "新增原因" and c3["revision_content"] == "新增说明"


class TestVersionReportFiveSegments:
    """《工卡改版清单》每格 5 个内容段：原 3 段 + 改版原因 + 修订内容。"""

    @staticmethod
    def _wb(report):
        return openpyxl.load_workbook(io.BytesIO(amro_sync.build_version_report_excel(report)))

    def test_revised_cell_five_segments_with_fields(self):
        wb = self._wb({"revised": [
            {"task_code": "C-1", "task_name": "卡一", "category": "电子",
             "old_wd": "2026-07-01", "new_wd": "2026-08-01",
             "revision_reason": "手册升版", "revision_content": "修订了步骤A"},
        ], "new_added": [], "cancelled": []})
        ws = wb["改版清单"]
        assert str(ws["A3"].value) == (
            "C-1\n卡一\n2026-07-01→2026-08-01\n改版原因：手册升版\n修订内容：修订了步骤A")

    def test_empty_values_still_emit_label_lines(self):
        wb = self._wb({"revised": [
            {"task_code": "C-1", "task_name": "卡一", "category": "电子",
             "old_wd": "2026-07-01", "new_wd": "2026-08-01",
             "revision_reason": "", "revision_content": ""},
        ], "new_added": [], "cancelled": []})
        lines = str(wb["改版清单"]["A3"].value).split("\n")
        assert len(lines) == 5
        assert lines[3] == "改版原因：" and lines[4] == "修订内容："

    def test_extra_lines_capped_at_two_display_lines(self):
        """改版原因/修订内容在现有列宽（24 字/行）下最多各占 2 个显示行，超出截断补 …。"""
        wb = self._wb({"revised": [
            {"task_code": "C-1", "task_name": "卡一", "category": "电子",
             "old_wd": "2026-07-01", "new_wd": "2026-08-01",
             "revision_reason": "因" * 80, "revision_content": "修" * 120},
        ], "new_added": [], "cancelled": []})
        ws = wb["改版清单"]
        lines = str(ws["A3"].value).split("\n")
        assert len(lines) == 5
        reason_line, content_line = lines[3], lines[4]
        assert reason_line.startswith("改版原因：") and reason_line.endswith("…")
        assert content_line.startswith("修订内容：") and content_line.endswith("…")
        assert len(reason_line) <= 48 and len(content_line) <= 48
        assert len(reason_line) > 24 and len(content_line) > 24   # 长文本实际占满 2 行再截
        # 行高按 5 段折行估算：1+1+1+2+2 = 7 行 → 105
        assert ws.row_dimensions[3].height == 7 * 15

    def test_short_extra_values_not_truncated(self):
        wb = self._wb({"revised": [
            {"task_code": "C-1", "task_name": "卡一", "category": "电子",
             "old_wd": "2026-07-01", "new_wd": "2026-08-01",
             "revision_reason": "优化工卡", "revision_content": "修订有效性"},
        ], "new_added": [], "cancelled": []})
        lines = str(wb["改版清单"]["A3"].value).split("\n")
        assert lines[3] == "改版原因：优化工卡"
        assert lines[4] == "修订内容：修订有效性"
        assert "…" not in lines[3] and "…" not in lines[4]

    def test_inner_newline_folded_for_extra_lines(self):
        wb = self._wb({"revised": [
            {"task_code": "C-1", "task_name": "卡一", "category": "电子",
             "old_wd": "2026-07-01", "new_wd": "2026-08-01",
             "revision_reason": "原因A\r\n原因B", "revision_content": "第一段\n第二段"},
        ], "new_added": [], "cancelled": []})
        lines = str(wb["改版清单"]["A3"].value).split("\n")
        assert len(lines) == 5, "值内换行必须折叠，否则段数超过 5"
        assert lines[3] == "改版原因：原因A 原因B"
        assert lines[4] == "修订内容：第一段 第二段"

    def test_identical_content_not_deduped_and_each_card_own_cell(self):
        """不按工卡组聚合、不去重：同组两张改版卡（文本完全相同）各自一格 5 段。"""
        same = {"category": "电子", "old_wd": "2026-07-01", "new_wd": "2026-08-01",
                "revision_reason": "优化工卡", "revision_content": "修订有效性"}
        wb = self._wb({"revised": [
            {"task_code": "C-1", "task_name": "同组卡", **same},
            {"task_code": "C-2", "task_name": "同组卡", **same},
        ], "new_added": [], "cancelled": []})
        ws = wb["改版清单"]
        a3, a4 = str(ws["A3"].value), str(ws["A4"].value)
        assert a3.split("\n")[0] == "C-1" and a4.split("\n")[0] == "C-2"
        assert a3.split("\n")[3:] == a4.split("\n")[3:] == ["改版原因：优化工卡", "修订内容：修订有效性"]
        assert ws["A5"].value is None

    def test_long_name_still_fully_output(self):
        """原有 3 段不减少内容：长工卡名称完整保留（仅自动换行），不截断。"""
        name = "很长的工卡名称" * 8
        wb = self._wb({"revised": [
            {"task_code": "C-1", "task_name": name, "category": "电子",
             "old_wd": "2026-07-01", "new_wd": "2026-08-01",
             "revision_reason": "原因", "revision_content": "内容"},
        ], "new_added": [], "cancelled": []})
        lines = str(wb["改版清单"]["A3"].value).split("\n")
        assert len(lines) == 5
        assert lines[1] == name
        assert lines[3:] == ["改版原因：原因", "修订内容：内容"]

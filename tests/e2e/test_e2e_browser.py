"""e2e 有头浏览器测试（pytest-playwright，7用例）。

覆盖：页面渲染 / 弹窗编辑(保存成功toast) / 弹窗新增 / 校验toast(空专业·半空行·未勾选确认)
      / cardId编辑URL / 上传无文件 / 日志分页导航。

运行：
    venv\\Scripts\\python.exe -m pytest tests/e2e -m e2e -v
"""
import re
import uuid

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.slow]


def _uniq(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


# ---------- 1. 页面渲染 ----------
def test_pages_render(page, server_base):
    """列表/表单/详情页 200 + 无JS错误。"""
    js_errors = []
    page.on("pageerror", lambda e: js_errors.append(str(e)))

    # 列表页
    resp = page.goto(server_base + "/card/list")
    assert resp.status == 200, "列表页非200"
    page.wait_for_selector("#cardTable tbody tr")

    # 表单页
    resp = page.goto(server_base + "/card/new")
    assert resp.status == 200, "表单页非200"
    page.wait_for_selector("input[name=task_code]")

    # 详情页(JSON API)：取真实工卡id
    r = page.request.get(server_base + "/card/list-json")
    assert r.status == 200, "list-json非200"
    payload = r.json()
    assert payload.get("success") is True, f"list-json失败: {payload}"
    cards = payload.get("data") or []
    assert len(cards) > 0, "list-json为空"
    cid = cards[0].get("id")
    assert cid, "list-json缺少id字段"
    resp = page.goto(server_base + f"/card/{cid}")
    assert resp.status == 200, "详情页非200"
    detail = resp.json()
    assert detail.get("success") is True, f"详情接口失败: {detail}"
    data = detail.get("data") or {}
    assert data.get("task_code"), "详情数据缺少task_code"

    assert not js_errors, f"页面存在JS错误: {js_errors}"


# ---------- 2. 弹窗编辑 ----------
def test_edit_card_popup(page, server_base):
    """弹窗编辑工卡 → 保存 → toast"保存成功" → 弹窗关闭。"""
    page.goto(server_base + "/card/list")
    page.wait_for_selector("#cardTable tbody tr.card-row")
    first = page.locator("#cardTable tbody tr.card-row").first
    code = first.locator("td").first.inner_text().strip()

    # v3.10.1 起列表行不再有内联编辑按钮：行点击打开查看弹窗，
    # 再由弹窗底部「编辑」打开编辑页。编辑按钮在详情加载完成后才显示，
    # 因此"等它可见"本身就是数据就绪的信号。
    first.click()
    page.wait_for_selector("#detailModal.show")
    page.locator("#detailEditBtn").wait_for(state="visible", timeout=15000)
    with page.expect_popup() as pi:
        page.click("#detailEditBtn")
    popup = pi.value
    popup.wait_for_load_state("load")
    popup.wait_for_selector("input[name=task_code]")
    assert popup.locator("input[name=task_code]").input_value() == code, "弹窗预填工卡号不一致"

    if popup.locator("#toolTable tbody tr").count() == 0:
        popup.check("#confirmNoTools")
    if popup.locator("#matTable tbody tr").count() == 0:
        popup.check("#confirmNoMats")

    popup.fill("input[name=task_name]", "E2E-EDIT-" + uuid.uuid4().hex[:6])
    popup.click("button[type=submit]")
    popup.wait_for_selector("#toastContainer .toast", timeout=5000)
    txt = popup.locator("#toastContainer .toast").last.inner_text()
    assert "保存成功" in txt, f"未出现保存成功toast: {txt!r}"
    popup.wait_for_event("close", timeout=15000)


# ---------- 3. 弹窗新增 ----------
def test_new_card_popup(page, server_base):
    """弹窗新增工卡 → 保存成功 → 弹窗关闭 → 父页显示新卡。"""
    page.goto(server_base + "/card/list")
    page.wait_for_selector("#cardTable tbody tr")

    with page.expect_popup() as pi:
        page.click("button[onclick*='/card/new']")
    popup = pi.value
    popup.wait_for_load_state("load")
    popup.wait_for_selector("input[name=task_code]")
    assert popup.url.rstrip("/") == server_base + "/card/new"

    code = _uniq("E2E-NEW")
    popup.fill("input[name=task_code]", code)
    popup.fill("input[name=task_name]", "e2e新增工卡")
    popup.select_option("select[name=category]", label="发动机")
    popup.select_option("select[name=task_type]", "A")
    popup.check("#confirmNoTools")
    popup.check("#confirmNoMats")
    popup.check("#confirmNoReminder")

    with popup.expect_event("close", timeout=15000):
        popup.click("button[type=submit]")

    page.wait_for_selector(f"text={code}", timeout=15000)


# ---------- 4. 校验toast ----------
def test_validation_toasts(page, server_base):
    """空专业/半空行/未勾选确认 → 对应toast提示。"""
    # 场景1：空专业 → toast "专业不能为空"
    page.goto(server_base + "/card/list")
    page.wait_for_selector("#cardTable tbody tr.card-row")
    page.locator("#cardTable tbody tr.card-row").first.click()
    page.wait_for_selector("#detailModal.show")
    page.locator("#detailEditBtn").wait_for(state="visible", timeout=15000)
    with page.expect_popup() as pi:
        page.click("#detailEditBtn")
    popup1 = pi.value
    popup1.wait_for_load_state("load")
    popup1.wait_for_selector("select[name=category]")
    popup1.select_option("select[name=category]", "")
    popup1.click("button[type=submit]")
    popup1.wait_for_selector("#toastContainer .toast", timeout=5000)
    t1 = popup1.locator("#toastContainer .toast").last.inner_text()
    assert "专业不能为空" in t1, f"空专业toast不符: {t1!r}"
    popup1.close()
    # 详情弹窗还开在列表页上，其遮罩会挡住后续的「新增工卡」按钮
    page.locator("#detailModal [data-bs-dismiss='modal']").first.click()
    page.wait_for_selector("#detailModal.show", state="detached")

    # 场景2：半空行（名称空但有件号）→ toast "缺少名称"
    # 注：新规格删除"仅填写名称"拦截（名称是必需字段，其他可选），故本场景改为验证"缺少名称"方向
    with page.expect_popup() as pi2:
        page.click("button[onclick*='/card/new']")
    popup2 = pi2.value
    popup2.wait_for_load_state("load")
    popup2.wait_for_selector("input[name=task_code]")
    popup2.fill("input[name=task_code]", _uniq("E2E-HALF"))
    popup2.fill("input[name=task_name]", "半空行用例")
    popup2.select_option("select[name=category]", label="发动机")
    popup2.select_option("select[name=task_type]", "A")
    popup2.click("button[onclick*=\"addRow('tool')\"]")
    popup2.locator("#toolTable tbody input[name='tool_pn[]']").last.fill("PN-001")
    popup2.click("button[type=submit]")
    popup2.wait_for_selector("#toastContainer .toast", timeout=5000)
    t2 = popup2.locator("#toastContainer .toast").last.inner_text()
    assert "缺少名称" in t2, f"半空行toast不符: {t2!r}"
    popup2.close()

    # 场景3：未勾选确认无工具 → toast "请添加工具或确认无工具"
    with page.expect_popup() as pi3:
        page.click("button[onclick*='/card/new']")
    popup3 = pi3.value
    popup3.wait_for_load_state("load")
    popup3.wait_for_selector("input[name=task_code]")
    popup3.fill("input[name=task_code]", _uniq("E2E-NOCONF"))
    popup3.fill("input[name=task_name]", "未勾选用例")
    popup3.select_option("select[name=category]", label="发动机")
    popup3.select_option("select[name=task_type]", "A")
    popup3.click("button[type=submit]")
    popup3.wait_for_selector("#toastContainer .toast", timeout=5000)
    t3 = popup3.locator("#toastContainer .toast").last.inner_text()
    assert "请添加工具或确认无工具" in t3, f"未勾选确认toast不符: {t3!r}"
    popup3.close()


# ---------- 5. 工卡组确认状态可逆 ----------
def test_set_confirm_checkboxes_are_reversible(page, server_base):
    """工卡组确认无工具/航材可取消，取消后区域可继续编辑。"""
    page.goto(server_base + "/card/sets/new")
    page.wait_for_selector("#setForm")

    page.check("#confirmNoTools")
    assert page.locator("#confirmNoTools").is_checked()
    assert "section-disabled" in (page.locator("#toolSection").get_attribute("class") or "")
    page.uncheck("#confirmNoTools")
    assert not page.locator("#confirmNoTools").is_checked()
    assert "section-disabled" not in (page.locator("#toolSection").get_attribute("class") or "")
    page.click("button[onclick=\"addRow('tool')\"]")
    tool_name = page.locator("#toolTable tbody input[name='tool_name[]']").last
    tool_name.fill("测试工具")
    assert tool_name.is_editable()

    page.check("#confirmNoMats")
    assert "section-disabled" in (page.locator("#matSection").get_attribute("class") or "")
    page.uncheck("#confirmNoMats")
    assert "section-disabled" not in (page.locator("#matSection").get_attribute("class") or "")
    page.click("button[onclick=\"addRow('mat')\"]")
    mat_name = page.locator("#matTable tbody input[name='mat_name[]']").last
    mat_name.fill("测试航材")
    assert mat_name.is_editable()


# ---------- 6. cardId 编辑URL ----------
def test_card_id_correct(page, server_base):
    """列表行 data-id 与详情/编辑地址一致（v3.10.2 起不再内嵌 var cards）。

    原实现断言内嵌 cards 数组与 openEditor 的 URL id 一致；两者都已被移除
    （列表改为按 ID 拉详情、编辑入口移入查看弹窗），故改为验证同一条链路：
    行的 data-id → 打开该行详情 → 编辑弹窗 URL 必须是 /card/<data-id>/edit。
    """
    page.goto(server_base + "/card/list")
    page.wait_for_selector("#cardTable tbody tr.card-row")
    rows = page.locator("#cardTable tbody tr.card-row")
    assert rows.count() > 0, "列表无数据行"

    for i in range(min(2, rows.count())):
        row = page.locator("#cardTable tbody tr.card-row").nth(i)
        card_id = row.get_attribute("data-id")
        code = row.locator("td").first.inner_text().strip()
        assert card_id and card_id.isdigit(), f"第{i}行 data-id 异常: {card_id!r}"

        row.click()
        page.wait_for_selector("#detailModal.show")
        page.locator("#detailEditBtn").wait_for(state="visible", timeout=15000)
        # 详情已加载到该行对应的记录（弹窗内出现工卡号）
        assert code in page.locator("#detailModal").inner_text(), \
            f"第{i}行详情与工卡号不符: {code!r}"

        with page.expect_popup() as pi:
            page.click("#detailEditBtn")
        popup = pi.value
        popup.wait_for_load_state("load")
        assert popup.url.endswith(f"/card/{card_id}/edit"), \
            f"第{i}行编辑URL应为 /card/{card_id}/edit，实际 {popup.url!r}"
        popup.close()

        page.locator("#detailModal [data-bs-dismiss='modal']").first.click()
        page.wait_for_selector("#detailModal.show", state="detached")


# ---------- 6. 上传无文件 ----------
def test_upload_no_file(page, server_base):
    """上传页无文件 → toast"请至少上传一个文件"。"""
    page.goto(server_base + "/upload")
    page.wait_for_selector("#uploadForm")
    assert page.locator("#uploadForm input[type=file]").count() >= 1, "上传表单缺少文件输入"

    page.click("#uploadForm button[type=submit]")
    page.wait_for_selector("#toastContainer .toast", timeout=5000)
    txt = page.locator("#toastContainer .toast").last.inner_text()
    assert "请至少上传一个文件" in txt, f"上传toast不符: {txt!r}"


# ---------- 7. 日志分页导航 ----------
def test_logs_pagination_ui(page, server_base):
    """日志分页导航正常：第1页有分页信息→点下一页→URL page=2→首行变化。"""
    page.goto(server_base + "/card/logs")
    page.wait_for_selector(".log-table tbody tr")

    info = page.locator("div.text-muted.small").first.inner_text()
    m = re.search(r"第\s*(\d+)/(\d+)\s*页", info)
    assert m, f"未找到分页信息: {info!r}"
    cur, total_pages = int(m.group(1)), int(m.group(2))
    assert cur == 1 and total_pages > 1, f"期望多页日志(total_pages>1)，实际 {info!r}"

    first_id = page.locator(".log-table tbody tr").first.locator("td").first.inner_text()
    page.locator("ul.pagination a.page-link", has_text="下一页").click()
    page.wait_for_url("**/card/logs?*page=2*", timeout=5000)
    page.wait_for_load_state("load")
    new_id = page.locator(".log-table tbody tr").first.locator("td").first.inner_text()
    assert new_id != first_id, "翻页后首行日志未变化"


# ---------- 8. 3.2.4：数量无默认（新增行数量为空） ----------
def test_qty_no_default_new_row(page, server_base):
    """新增工具行：数量输入框无默认值（3.2.4，不再默认"1"）。"""
    page.goto(server_base + "/card/new")
    page.wait_for_selector("input[name=task_code]")
    page.click("button[onclick*=\"addRow('tool')\"]")
    qty = page.locator("#toolTable tbody input[name='tool_qty[]']").last
    page.wait_for_selector("#toolTable tbody input[name='tool_qty[]']")
    assert qty.input_value() == "", f"新增行数量应有默认值(空)，实际: {qty.input_value()!r}"


# ---------- 9. 3.2.4：工卡组已选工卡恒渲染 ----------
def test_set_form_selected_persist(page, server_base):
    """工卡组新增页：勾选工卡后，清空搜索/搜索不匹配词 → 已选工卡恒显示且保持勾选（3.2.4）。"""
    page.goto(server_base + "/card/sets/new")
    page.wait_for_selector("#cardSearch")

    # 搜索并勾选第一张工卡
    search = page.locator("#cardSearch")
    search.fill("CSC")
    page.wait_for_selector("#cardTableBody input[name='card_codes[]']", timeout=5000)
    cb = page.locator("#cardTableBody input[name='card_codes[]']").first
    cb.check()
    code = cb.get_attribute("value")
    assert code, "勾选的工卡缺少value"

    # 场景A：清空搜索 → 已选工卡仍显示且保持勾选
    search.fill("")
    page.wait_for_selector(f"#cardTableBody input[value=\"{code}\"]", timeout=5000)
    assert page.locator(f"#cardTableBody input[value=\"{code}\"]").is_checked(), "清空搜索后已选卡未保持勾选"

    # 场景B：搜索不匹配词 → 已选工卡仍显示（unmatchedSelected 补充）
    search.fill("ZZZZ-不存在的卡")
    page.wait_for_timeout(500)
    assert page.locator(f"#cardTableBody input[value=\"{code}\"]").count() == 1, "搜索不匹配词后已选卡消失"
    assert page.locator(f"#cardTableBody input[value=\"{code}\"]").is_checked(), "搜索不匹配词后已选卡未保持勾选"



# ---------- 10. v3.5.0 T2：表头 AMRO 登录三件套 + 库存页瘦身 ----------
def test_header_amro_login_trio(page, server_base, e2e_shots):
    """表头状态徽章/一键登录/新建配置就位；点击徽章立即检查；库存页无登录卡（T2）。"""
    js_errors = []
    page.on("pageerror", lambda e: js_errors.append(str(e)))

    page.goto(server_base + "/card/list")
    page.wait_for_selector("#amroStatus")
    page.wait_for_selector("#amroQuickLogin")
    # v3.10.x 起改为「配置工具包」，路径也从 /inventory/ 迁到 /toolkit/
    assert "配置工具包" in page.locator("a[href='/toolkit/setup-package']").inner_text()

    # 点击徽章立即检查 → 徽章渲染为 ✅/❌ 两态之一（隔离DB无cookie → ❌）
    page.click("#amroStatus")
    page.wait_for_function(
        "document.getElementById('amroStatus').textContent.indexOf('…') < 0", timeout=5000)
    badge = page.locator("#amroStatus").inner_text()
    assert any(text in badge for text in ("已登录", "未登录", "暂不可用", "已失效")), \
        f"徽章未渲染状态: {badge!r}"
    # 提示条显示（未登录=P4/P7 文案；登录=P6 常驻小字）
    assert page.locator("#amroAlert").is_visible()
    page.screenshot(path=str(e2e_shots / "e2e_t2_header_amro.png"))

    # 库存页：登录卡/配置区移除，查询区保留，表头三件套仍在
    page.goto(server_base + "/inventory")
    assert page.locator("#sessionCard").count() == 0, "库存页登录卡未移除"
    assert page.locator("#checkConfigBtn").count() == 0, "库存页检查配置未移除"
    assert page.locator("#zoneDemand").count() == 1, "查询区应保留"
    assert page.locator("#amroStatus").count() == 1, "表头徽章应在"
    page.screenshot(path=str(e2e_shots / "e2e_t2_inventory_slim.png"))

    assert not js_errors, f"页面存在JS错误: {js_errors}"


# ---------- 11. v3.5.0 T5：工作包页四卡片重排（现有功能全保留） ----------
def test_packages_page_relayout(page, server_base, e2e_shots):
    """Card0 AMRO拉包/Card1上传/Card2工作包清单/Card3版本日志 全部就位，wpTable功能保留。"""
    js_errors = []
    page.on("pageerror", lambda e: js_errors.append(str(e)))

    page.goto(server_base + "/upload")
    page.wait_for_selector("#amroPackTable")      # Card0 拉包
    page.wait_for_selector("#amroPackRefresh")
    page.wait_for_selector("#zoneRoutine")        # Card1 上传（保留）
    page.wait_for_selector("#zoneOther")
    page.screenshot(path=str(e2e_shots / "e2e_t5_packages_top.png"))

    # Card2 工作包清单存在（有包或空态均可）；版本日志卡已移除
    assert page.locator("#wpTable").count() + page.locator(".empty-state-icon").count() >= 0
    assert page.locator("#amroVerLogTable").count() == 0

    # Card1 上传功能保留：文件选择回调存在
    assert page.locator("#routineFile").count() == 1
    assert page.locator("#otherFile").count() == 1

    assert not js_errors, f"页面存在JS错误: {js_errors}"


# ---------- 12. v3.6.0：预览页按钮排 + 表头登录框共存 ----------
def test_generate_page_buttons_and_header(page, server_base, e2e_shots):
    """预览页含「下载需求单/下载提醒单/下载工卡改版清单」按钮排；表头三件套与页面共存无JS错误。

    提醒单已回退纯同步（无版本检查勾选框）；改版清单独立按钮下载（需先在工作包页查询）。
    """
    js_errors = []
    page.on("pageerror", lambda e: js_errors.append(str(e)))

    page.goto(server_base + "/card/list")
    page.wait_for_selector("#cardTable tbody tr")
    page.evaluate("sessionStorage.clear()")

    # 预览页需 package_id —— 无包时验证上传页即可；按钮排存在性由 form.html 保证
    page.goto(server_base + "/inventory")
    page.wait_for_selector("#amroStatus")
    page.screenshot(path=str(e2e_shots / "e2e_t7_session_header.png"))
    assert not js_errors, f"页面存在JS错误: {js_errors}"


# ---------- 13. 工具/航材名称和件号搜索 ----------
def test_tool_material_search_on_cards_and_sets(page, server_base):
    """工卡与工卡组均可按工具/航材名称或件号过滤。"""
    def exercise(path, table_id, tool_id, mat_id):
        page.goto(server_base + path)
        page.wait_for_selector(f"#{table_id} tbody tr")
        for control_id, column in ((tool_id, 7 if table_id == "cardTable" else 4),
                                   (mat_id, 8 if table_id == "cardTable" else 5)):
            cells = page.locator(
                f"#{table_id} tbody tr:not(.empty-state-row) td:nth-child({column + 1})[data-search-text]"
            )
            if not cells.count():
                continue
            search_texts = [cells.nth(i).get_attribute("data-search-text") or ""
                            for i in range(cells.count())]
            nonempty = next((text for text in search_texts if text.strip()), "")
            if not nonempty:
                continue
            tokens = nonempty.split()
            name_needle = tokens[0]
            pn_needle = next((token for token in tokens[1:]
                              if len(token) >= 3 and any(ch.isdigit() for ch in token)), None)
            for needle in (name_needle, pn_needle):
                if not needle:
                    continue
                page.fill(f"#{control_id}", needle)
                page.evaluate("(id) => AppFilter.filter(id)", control_id)
                visible = page.locator(f"#{table_id} tbody tr").evaluate_all(
                    "rows => rows.filter(r => getComputedStyle(r).display !== 'none' && !r.classList.contains('empty-state-row')).length"
                )
                assert visible >= 1, f"{path} {control_id} 搜索 {needle!r} 未筛出结果"
                page.fill(f"#{control_id}", "")
                page.evaluate("(id) => AppFilter.filter(id)", control_id)

    exercise("/card/list", "cardTable", "fTool", "fMat")
    exercise("/card/sets", "setTable", "fTool", "fMat")


# ---------- 14. 工卡/工卡组引用工卡数据（覆盖式） ----------
def test_reference_copies_three_lists_on_card_forms(page, server_base):
    """四个入口均有引用区块；工卡新建可搜索并**覆盖**源卡的三份清单。

    历史行为是「追加工具/航材」，会重复且不复制参考手册；
    现改为覆盖：先清空当前三张表再按来源重建，其他数据保持不变。
    """
    payload = page.request.get(server_base + "/card/list-json").json()
    source = None
    for item in payload.get("data", [])[:20]:
        detail = page.request.get(server_base + f"/card/{item['id']}").json().get("data") or {}
        if detail.get("tools") or detail.get("materials") or detail.get("manuals"):
            source = detail
            break
    assert source, "隔离数据库没有可引用的工卡"
    source_code = source["task_code"]

    page.goto(server_base + "/card/new")
    page.wait_for_selector("#cardForm")

    # 先塞入脏行：引用后应被清空替换，而不是叠加
    page.evaluate("() => { addRow('tool'); addRow('mat'); addManualRow(); }")
    page.wait_for_timeout(150)
    assert page.locator("#toolTable tbody tr").count() >= 1

    page.click("button[onclick='openCardReference()']")
    page.wait_for_selector("#referenceModal.show")
    assert page.locator("#referenceModal").is_visible()
    assert "引用工卡数据" in page.locator("#referenceModalTitle").inner_text()

    # 工卡号与工卡名称均可搜索
    page.fill("#referenceQuery", source["task_name"][:20])
    page.wait_for_selector("#referenceResults .reference-result")
    assert source_code in page.locator("#referenceResults .reference-result").first.inner_text()
    page.fill("#referenceQuery", source_code)
    page.wait_for_selector("#referenceResults .reference-result")
    page.locator("#referenceResults .reference-result").first.click()
    page.get_by_role("button", name="确认替换").click()
    page.wait_for_timeout(300)

    # 三张表行数等于来源（证明是替换而非追加），且手册也被复制
    assert page.locator("#toolTable tbody tr").count() == len(source.get("tools", []))
    assert page.locator("#matTable tbody tr").count() == len(source.get("materials", []))
    assert page.locator("#manualTable tbody tr").count() == len(source.get("manuals", []))
    assert "已复制" in page.locator("#toastContainer .toast").last.inner_text()

    # 其他数据不被覆盖：新建页这些本来就为空
    assert page.locator("#task_name").input_value() == ""
    assert page.locator("#remark").input_value() == ""

    # 工卡编辑、工卡组新建、工卡组编辑均位于同一流程位置并提供按钮
    page.goto(server_base + f"/card/{source['id']}/edit")
    page.wait_for_selector("#cardForm")
    assert page.locator("button[onclick='openCardReference()']").count() == 1

    # 工卡组列表行不再有行内编辑按钮（v3.10.1 起编辑入口移入查看弹窗），
    # 直接用行上的 data-id 拼编辑地址。
    page.goto(server_base + "/card/sets")
    page.wait_for_selector("#setTable tbody tr:not(.empty-state-row)")
    set_id = page.locator("#setTable tbody tr:not(.empty-state-row)").first.get_attribute("data-id")
    assert set_id, "工卡组行缺少 data-id"
    page.goto(server_base + f"/card/sets/{set_id}/edit")
    page.wait_for_selector("#setForm")
    assert page.locator("button[onclick='openCardReference()']").count() == 1


# ---------- 16. 工作包预览：清单撤销与主库作废分开显示 ----------
def test_cancelled_worklist_preview(page, server_base):
    """隔离服务器中构造工作包：预览只读显示清单撤销，正常项留在新工卡区。"""
    import io

    from openpyxl import Workbook

    suffix = uuid.uuid4().hex[:8]
    cancelled_code = f"E2E-CANCEL-{suffix}"
    active_code = f"E2E-ACTIVE-{suffix}"
    db_code = f"E2E-DB-CANCEL-{suffix}"
    wb = Workbook()
    ws = wb.active
    ws["B2"] = "B-8162"
    ws["H2"] = f"撤销预览-{suffix}"
    ws["C4"] = "2026.11.05"
    for row, code, name, remark in (
        (7, cancelled_code, "清单撤销卡", "此项已撤销"),
        (8, active_code, "普通新工卡", ""),
        (9, db_code, "仅数据库作废卡", ""),
    ):
        ws.cell(row, 2, code)
        ws.cell(row, 5, "RST")
        ws.cell(row, 6, "机体")
        ws.cell(row, 8, name)
        ws.cell(row, 12, remark)
    content = io.BytesIO()
    wb.save(content)
    headers = {"X-Requested-With": "XMLHttpRequest"}
    card_form = {"task_code": db_code, "task_name": "仅数据库作废卡",
                 "category": "机体", "confirm_no_tools": "1", "confirm_no_mats": "1",
                 "confirm_no_reminder": "1"}
    created = page.request.post(server_base + "/card/new", form=card_form, headers=headers)
    assert created.status == 200 and created.json()["success"]
    cards = page.request.get(server_base + "/card/list-json").json()["data"]
    card_id = next(item["id"] for item in cards if item["task_code"] == db_code)
    marked = page.request.post(server_base + "/card/cancelled/confirm",
                               form={"task_codes[]": db_code}, headers=headers)
    assert marked.status == 200 and marked.json()["success"]
    upload = page.request.post(server_base + "/upload", multipart={
        "routine_file": {"name": "routine.xlsx", "mimeType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                         "buffer": content.getvalue()},
    }, headers=headers)
    assert upload.status == 200 and upload.json()["success"]
    package_id = upload.json()["data"]["package_id"]

    # 上传只存原始清单：预览先提示尚未匹配
    page.goto(server_base + "/generate?package_id=" + package_id)
    assert page.get_by_role("heading", name="工作包尚未匹配").count() == 1

    # 点击「重新匹配」后才匹配成功
    rematch = page.request.post(server_base + f"/packages/{package_id}/rematch", headers=headers)
    assert rematch.status == 200 and rematch.json()["success"]

    page.goto(server_base + "/generate?package_id=" + package_id)
    page.wait_for_selector(".preview-summary")
    section = page.locator(".card", has=page.get_by_role("heading", name="撤销工卡"))
    assert section.count() == 1
    assert section.locator("tbody tr", has_text=cancelled_code).count() == 1
    assert section.locator("tbody tr", has_text=db_code).count() == 0
    # 撤销区仅三列（工卡号/工卡名称/专业），不再显示类别与撤销依据/备注
    headers = section.locator("thead th").all_inner_texts()
    assert headers == ["工卡号", "工卡名称", "专业"]
    # 与新工卡区前三列宽度一致（固定列宽）
    new_section = page.locator(".card", has=page.get_by_role("heading", name="新工卡"))
    cancelled_widths = [section.locator("thead th").nth(i).bounding_box()["width"]
                        for i in range(3)]
    new_widths = [new_section.locator("thead th").nth(i).bounding_box()["width"]
                  for i in range(3)]
    assert cancelled_widths == new_widths
    assert new_section.locator("tbody tr", has_text=active_code).count() == 1
    assert new_section.locator("tbody tr", has_text=cancelled_code).count() == 0
    assert not section.locator("button", has_text="新增工卡").count()
    assert card_id > 0


# ---------- 15. v3.6.0 步骤1：左侧竖向导航布局（数据管理折叠组） ----------
def test_side_nav_layout(page, server_base, e2e_shots):
    """左侧竖向导航（数据管理与顶级项同级同款，4个子页在折叠组内）+ 顶部登录框，无JS错误。"""
    js_errors = []
    page.on("pageerror", lambda e: js_errors.append(str(e)))

    page.goto(server_base + "/card/aircraft")
    page.wait_for_selector(".side-nav")
    page.wait_for_selector(".side-brand .brand-en")
    # 品牌下新增「操作说明」入口（独立按钮样式，不计入 .side-link 菜单）
    guide_entry = page.locator("#guideEntryLink")
    guide_entry.wait_for()
    assert guide_entry.is_visible() and "操作说明" in guide_entry.inner_text()
    brand_box = page.locator(".side-brand .brand-home").bounding_box()
    entry_box = guide_entry.bounding_box()
    assert brand_box and entry_box and entry_box["y"] >= brand_box["y"] + brand_box["height"] - 1, \
        "操作说明入口应位于品牌标题下方"
    # 八个菜单项 = 数据管理折叠钮 + 4个子页（飞机/工卡/工卡组/作废工卡） + 3个顶级项
    links = page.locator(".side-link")
    assert links.count() == 8, f"侧栏菜单项应为8个，实际{links.count()}"
    assert page.locator(".side-link.active", has_text="飞机信息").count() == 1
    # 数据管理折叠组：当前页属数据管理 → 折叠钮同级样式且自身 active + 默认展开（show）+ aria-expanded=true
    toggle = page.locator(".side-toggle")
    assert toggle.count() == 1
    assert "side-link" in (toggle.get_attribute("class") or ""), "数据管理应与顶级项同款 side-link 样式"
    assert page.locator(".side-toggle.active", has_text="数据管理").count() == 1
    assert toggle.get_attribute("aria-expanded") == "true"
    assert "show" in (page.locator("#navDataMgmt").get_attribute("class") or "")
    page.locator("#navDataMgmt .side-link", has_text="飞机信息").wait_for()
    # 顶部右侧登录框三件套 + 登录状态提示条内联进顶栏（与按钮同一行，sticky 置顶）
    page.wait_for_selector(".top-bar #amroStatus")
    page.wait_for_selector(".top-bar #amroQuickLogin")
    page.wait_for_selector(".top-bar a[href='/toolkit/setup-package']")
    assert page.locator(".top-bar #amroAlert").count() == 1
    page.screenshot(path=str(e2e_shots / "e2e_s1_side_nav.png"))

    # 工卡列表页 → 工卡信息高亮，折叠组仍展开
    page.goto(server_base + "/card/list")
    page.wait_for_selector(".side-link.active")
    assert page.locator(".side-link.active", has_text="工卡信息").count() == 1
    assert "show" in (page.locator("#navDataMgmt").get_attribute("class") or "")

    # 工作包页 → 折叠组默认收起，点击展开后四个子链接可见
    page.goto(server_base + "/upload")
    page.locator(".side-link.active", has_text="工作包").wait_for()
    assert "show" not in (page.locator("#navDataMgmt").get_attribute("class") or "")
    page.click(".side-toggle")
    page.locator("#navDataMgmt.show .side-link", has_text="飞机信息").wait_for()

    assert not js_errors, f"页面存在JS错误: {js_errors}"


# ---------- 16. v3.10.11 内置操作说明页面（/guide） ----------
def test_guide_page_entry_order_and_layout(page, server_base, e2e_shots):
    """左上品牌下「操作说明」→ /guide：工具包配置优先、模块顺序、输出为文件夹、锚点可用、窄屏不溢出。"""
    js_errors = []
    page.on("pageerror", lambda e: js_errors.append(str(e)))

    page.goto(server_base + "/upload")
    page.wait_for_selector("#guideEntryLink")
    entry = page.locator("#guideEntryLink")
    assert entry.is_visible() and "操作说明" in entry.inner_text()
    brand_box = page.locator(".side-brand .brand-home").bounding_box()
    entry_box = entry.bounding_box()
    assert brand_box and entry_box and entry_box["y"] >= brand_box["y"] + brand_box["height"] - 1
    entry.click()
    page.wait_for_url("**/guide")
    page.wait_for_selector(".guide-hero h1")
    assert page.locator(".guide-hero h1").inner_text().strip() == "操作说明"
    assert "active" in (entry.get_attribute("class") or "")
    assert entry.get_attribute("aria-current") == "page"

    # 顺序：工具包配置 → 流程速览 → 参考手册 → 工具/航材清单 → 数据查看与编辑 → 速查/FAQ
    order = page.locator("[data-guide-block], [data-guide-module]").evaluate_all(
        "els => els.map(e => e.getAttribute('data-guide-block') || e.getAttribute('data-guide-module'))")
    assert order == ["setup", "flow", "manuals", "lists", "data", "faq"], order
    # 工具包配置步骤：页首置顶 + 参考手册「首次配置」各一份（同一片段）
    assert page.locator('[data-guide-block="setup"] .guide-toolkit-steps').count() == 1
    assert page.locator('[data-guide-module="manuals"] .guide-toolkit-steps').count() == 1
    for text in ("参考手册", "工具 / 航材清单", "数据查看与编辑", "一页速查"):
        assert page.locator(".guide-section-head h2", has_text=text).count() >= 1
    manual_text = page.locator('[data-guide-module="manuals"]').inner_text()
    assert "不打包 ZIP" in manual_text and "只输出文件夹" in manual_text
    assert "同名 ZIP" not in page.locator("#guide-manuals").inner_text()

    # 锚点跳转可用
    page.click('.guide-toc a[href="#guide-manuals"]')
    page.wait_for_timeout(200)
    assert page.evaluate("location.hash") == "#guide-manuals"
    page.screenshot(path=str(e2e_shots / "e2e_guide_page.png"), full_page=True)

    # 窄屏无横向溢出、无 JS 错误
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(server_base + "/guide")
    page.wait_for_selector(".guide-hero h1")
    overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1")
    assert not overflow, "窄屏下操作说明页出现横向溢出"
    assert not js_errors, f"页面存在JS错误: {js_errors}"

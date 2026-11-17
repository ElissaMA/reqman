"""下载类端点不得触发重新匹配：点击下载后工作包匹配结果必须保持原样。

用「matched 与 all_items 故意不一致」的工作包作为探针：若下载路径偷偷重新匹配，
matched 会被按 all_items 重建，数量必然变化，测试即可发现。
"""

import copy

AJAX = {"X-Requested-With": "XMLHttpRequest"}
MATCH_KEYS = ("matched", "new_cards", "cancelled", "cancelled_count", "is_matched", "generated_at")


def _item(code, name, **extra):
    base = {
        "task_code": code, "task_name": name, "category": "发动机", "task_type": "RST",
        "source": "例行", "card_ok": True, "reminder_confirmed": True,
        "reminder_type": "例行", "status": "matched",
        "tools": [{"device_name": f"{name}工具", "part_number": "T-1", "quantity": "1",
                   "remark": "", "usage_type": ""}],
        "materials": [{"material_name": f"{name}航材", "part_number": "M-1", "quantity": "1",
                       "remark": "", "usage_type": ""}],
        "manuals": [{"url": f"http://tp3.sichuanair.com:8000/airnavx/document/{code}/toc"
                            f"?itemId={code}", "label": name}],
    }
    base.update(extra)
    return base


def _stale_matched_package(store, *, is_matched=True):
    """all_items 有 3 张卡，但 matched 只保留 1 张（人为制造「未重匹配」的痕迹）。"""
    kept = _item("DL-KEEP-001", "保留卡")
    dropped = _item("DL-DROP-002", "未匹配卡")
    third = _item("DL-DROP-003", "未匹配卡2")
    pkg = {
        "reg": "B-8162", "description": "下载不重匹配探针包", "date": "2026-11-05",
        "aircraft_info": {"reg": "B-8162", "description": "下载不重匹配探针包",
                          "type": "A320-214", "date": "2026-11-05"},
        "all_items": [kept, dropped, third],
        "matched": [kept],
        "new_cards": [],
        "cancelled": [],
        "cancelled_count": 0,
        "routine_count": 3,
        "other_count": 0,
        "is_matched": is_matched,
        "generated_at": "2026-11-17 10:00",
    }
    if not is_matched:
        for key in ("matched", "new_cards", "cancelled", "cancelled_count",
                    "routine_count", "other_count", "generated_at"):
            pkg.pop(key, None)
        pkg["is_matched"] = False
        pkg["generated_at"] = None
    return store.save_work_package(pkg)


def _snapshot(store, package_id):
    pkg = store.get_work_package(package_id)
    return copy.deepcopy({key: pkg.get(key) for key in MATCH_KEYS})


def _get(client, url, params):
    return client.get(url, query_string=params)


DOWNLOAD_ENDPOINTS = (
    "/generate",
    "/generate/reminder",
    "/generate/tool-list",
    "/generate/chemical-list",
)


def test_downloads_never_rematch(client, store):
    """四个导出端点调用后，匹配结果逐字节不变（不会按 all_items 重建）。"""
    pkg = _stale_matched_package(store)
    package_id = pkg["package_id"]
    before = _snapshot(store, package_id)
    assert before["is_matched"] is True
    assert len(before["matched"]) == 1          # 探针：只匹配了 1 张

    for url in DOWNLOAD_ENDPOINTS:
        resp = client.post(url, data={"package_id": package_id, "reg": "B-8162",
                                      "date": "2026-11-05"})
        assert resp.status_code == 200, f"{url} 返回 {resp.status_code}"
        assert _snapshot(store, package_id) == before, f"{url} 改动了匹配结果（疑似重新匹配）"


def test_manuals_endpoints_never_rematch(client, store):
    """参考手册的统计与清单接口同样不得改动匹配结果。"""
    store.add_aircraft(reg="B-8162", model="A320-214", engine="CFM56",
                       msn="06421", fsn="033")
    pkg = _stale_matched_package(store)
    package_id = pkg["package_id"]
    before = _snapshot(store, package_id)

    summary = _get(client, "/generate/manuals-summary", {"package_id": package_id})
    assert summary.status_code == 200
    worklist = _get(client, "/generate/manuals-worklist",
                    {"package_id": package_id, "category": "发动机"})
    assert worklist.status_code == 200
    assert _snapshot(store, package_id) == before


def test_unmatched_package_downloads_do_not_auto_match(client, store):
    """未匹配工作包点下载必须报错提示先匹配，且不得顺手匹配。"""
    pkg = _stale_matched_package(store, is_matched=False)
    package_id = pkg["package_id"]
    before = _snapshot(store, package_id)
    assert before["is_matched"] is False

    for url in DOWNLOAD_ENDPOINTS:
        resp = client.post(url, data={"package_id": package_id, "reg": "B-8162"},
                           headers=AJAX)
        assert resp.status_code == 409, f"{url} 应拒绝未匹配包，实际 {resp.status_code}"
        assert resp.get_json()["error_code"] == "PACKAGE_NOT_MATCHED"
        after = _snapshot(store, package_id)
        assert after == before, f"{url} 在下载时自动匹配了工作包"
        assert not after["matched"], f"{url} 落库了匹配结果"


def test_only_rematch_changes_match_state(client, store):
    """唯一能改变匹配结果的入口是「重新匹配」。"""
    pkg = _stale_matched_package(store)
    package_id = pkg["package_id"]
    assert len(store.get_work_package(package_id)["matched"]) == 1

    resp = client.post(f"/packages/{package_id}/rematch", headers=AJAX)
    assert resp.status_code == 200 and resp.get_json()["success"]
    assert len(store.get_work_package(package_id)["matched"]) != 1   # 重新匹配后已重建

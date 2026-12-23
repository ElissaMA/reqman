"""AMRO 连接器单元测试（mock httpx）"""
import asyncio
import json

import httpx
import pytest

from reqman.services.connectors import amro


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _isolate_amro(monkeypatch, tmp_path):
    """隔离 AMRO 审计落盘与限速：所有调用写临时审计文件且不真实等待。"""
    monkeypatch.setattr(amro, "_audit_path", lambda: tmp_path / "amro_audit.jsonl")
    monkeypatch.setattr(amro.time, "monotonic", lambda: 1e9)
    # 不真实等待：限速用 asyncio.sleep，mock 为异步空操作，避免测试中累积休眠
    async def _no_sleep(_):
        return None
    monkeypatch.setattr(amro.asyncio, "sleep", _no_sleep)


def _make_client(json_body):
    class _FakeResp:
        def __init__(self, body, status=200):
            self._body = body
            self.status_code = status

        def raise_for_status(self):
            if self.status_code >= 400:
                raise httpx.HTTPStatusError("err", request=None, response=None)

        def json(self):
            return self._body

    class _FakeClient:
        def __init__(self):
            self.data = {}

        async def post(self, url, data=None, cookies=None, timeout=None):
            self.data = {"url": url, "data": data, "cookies": cookies}
            return _FakeResp(json_body)

    return _FakeClient(), _FakeResp


class TestIsKunming:
    def test_kunming_prefix(self):
        assert amro.is_kunming("KM123") is True

    def test_non_kunming(self):
        assert amro.is_kunming("CD100") is False

    def test_empty(self):
        assert amro.is_kunming("") is False


class TestAmroClient:
    """统一客户端：AMRO 网关按 UA 拦截非浏览器指纹，所有调用必须带 AMRO_USER_AGENT"""

    def test_client_carries_user_agent_and_strict_tls(self):
        client = amro.amro_client()
        try:
            assert client.headers["User-Agent"] == amro.AMRO_USER_AGENT
            assert "python-httpx" not in amro.AMRO_USER_AGENT
        finally:
            _run(client.aclose())

    def test_client_keeps_extra_headers(self):
        client = amro.amro_client(headers={"X-Test": "1"})
        try:
            assert client.headers["X-Test"] == "1"
            assert client.headers["User-Agent"] == amro.AMRO_USER_AGENT
        finally:
            _run(client.aclose())

    def test_403_raises_blocked_and_audits(self, tmp_path, monkeypatch):
        class _BlockedResp:
            status_code = 403

            def raise_for_status(self):
                raise AssertionError("403 应在 raise_for_status 前被拦截")

            def json(self):
                raise AssertionError("403 不应解析 body")

        class _BlockedClient:
            async def post(self, url, data=None, cookies=None, timeout=None):
                return _BlockedResp()

        audit = tmp_path / "audit.jsonl"
        monkeypatch.setattr(amro, "_audit_path", lambda: audit)
        with pytest.raises(amro.AmroBlocked, match="403"):
            _run(amro.query_plugin(_BlockedClient(), {}, "DA_ACREG_LIST", {"page": "1"}))
        line = json.loads(audit.read_text(encoding="utf-8").splitlines()[-1])
        assert line["code"] == 403

    def test_403_not_retried(self, tmp_path, monkeypatch):
        calls = []

        class _BlockedResp:
            status_code = 403

            def raise_for_status(self):
                pass

            def json(self):
                return {}

        class _BlockedClient:
            async def post(self, url, data=None, cookies=None, timeout=None):
                calls.append(url)
                return _BlockedResp()

        monkeypatch.setattr(amro, "_audit_path", lambda: tmp_path / "audit.jsonl")
        with pytest.raises(amro.AmroBlocked):
            _run(amro.query_plugin(_BlockedClient(), {}, "DA_ACREG_LIST", {"page": "1"}))
        assert len(calls) == 1


class TestQueryKunmingStock:
    def test_sums_kunming_only(self):
        body = {"code": 200, "data": [
            {"swerk": "KM01", "clabs": 5, "meins": "EA", "maktx": "螺钉"},
            {"swerk": "KM02", "clabs": 3, "meins": "EA", "maktx": ""},
            {"swerk": "CD01", "clabs": 100, "meins": "EA", "maktx": ""},
        ]}
        client, _ = _make_client(body)
        stock = _run(amro.query_kunming_stock(client, {"k": "v"}, "PN-1"))
        assert stock is not None
        assert stock.total_qty == 8.0
        assert stock.unit == "EA"
        assert stock.pn_desc == "螺钉"

    def test_session_expired_raises(self):
        client, _ = _make_client({"code": 100, "msg": "会话过期"})
        with pytest.raises(RuntimeError, match="登录已失效"):
            _run(amro.query_kunming_stock(client, {}, "PN-1"))

    def test_all_requests_fail_returns_none(self):
        class _FailResp:
            status_code = 200

            def raise_for_status(self):
                raise httpx.ConnectError("no net")

            def json(self):
                raise AssertionError("should not reach")

        class _FailClient:
            async def post(self, url, data=None, cookies=None, timeout=None):
                return _FailResp()

        stock = _run(amro.query_kunming_stock(_FailClient(), {}, "PN-1"))
        assert stock is None


class TestQueryPlugin:
    """v3.5.0 通用只读调用器：白名单/限速/审计/会话异常"""

    def test_whitelist_rejects_write_plugin(self):
        client, _ = _make_client({"code": 200, "data": []})
        with pytest.raises(ValueError):
            _run(amro.query_plugin(client, {}, "BM_RWJS_JS", {}))
        assert client.data == {}  # 白名单外零外呼

    def test_session_expired_raises(self, tmp_path, monkeypatch):
        client, _ = _make_client({"code": 100, "msg": "会话过期"})
        monkeypatch.setattr(amro, "_audit_path", lambda: tmp_path / "audit.jsonl")
        monkeypatch.setattr(amro.time, "monotonic", lambda: 1e9)
        monkeypatch.setattr(amro.time, "sleep", lambda s: None)
        with pytest.raises(amro.AmroSessionExpired):
            _run(amro.query_plugin(client, {}, "DA_ACREG_LIST", {"page": "1"}))

    def test_audit_line_written(self, tmp_path, monkeypatch):
        client, _ = _make_client({"code": 200, "data": []})
        audit = tmp_path / "audit.jsonl"
        monkeypatch.setattr(amro, "_audit_path", lambda: audit)
        monkeypatch.setattr(amro.time, "monotonic", lambda: 1e9)
        monkeypatch.setattr(amro.time, "sleep", lambda s: None)
        _run(amro.query_plugin(client, {}, "DA_ACREG_LIST", {"page": "1"}))
        line = json.loads(audit.read_text(encoding="utf-8").splitlines()[-1])
        assert line["plugin"] == "DA_ACREG_LIST" and line["code"] == 200

    def test_audit_does_not_record_cookies(self, tmp_path, monkeypatch):
        client, _ = _make_client({"code": 200, "data": []})
        audit = tmp_path / "audit.jsonl"
        monkeypatch.setattr(amro, "_audit_path", lambda: audit)
        monkeypatch.setattr(amro.time, "monotonic", lambda: 1e9)
        monkeypatch.setattr(amro.time, "sleep", lambda s: None)

        secret = "JSESSIONID-SECRET-VALUE"
        _run(amro.query_plugin(
            client, {"JSESSIONID": secret}, "DA_ACREG_LIST", {"page": "1"}))

        text = audit.read_text(encoding="utf-8")
        assert secret not in text
        assert "JSESSIONID" not in text

    def test_audit_rotation_shifts_files(self, tmp_path, monkeypatch):
        audit = tmp_path / "audit.jsonl"
        audit.write_bytes(b"x" * 100)
        previous = tmp_path / "audit.jsonl.1"
        previous.write_text("previous", encoding="utf-8")

        monkeypatch.setattr(amro, "AMRO_AUDIT_MAX_BYTES", 10)
        amro._rotate_audit_if_needed(audit)

        assert not audit.exists()
        assert (tmp_path / "audit.jsonl.1").read_bytes() == b"x" * 100
        assert (tmp_path / "audit.jsonl.2").read_text(encoding="utf-8") == "previous"

    def test_fetch_all_pages_zero_total_with_rows(self, tmp_path, monkeypatch):
        """BM_TSK_LIST 语义：total 恒 0 但有行 → 按空页终止不空转"""
        pages = {1: [{"i": i} for i in range(10)], 2: [{"i": 10}], 3: []}

        class _Resp:
            status_code = 200

            def __init__(self, body):
                self._body = body

            def raise_for_status(self):
                pass

            def json(self):
                return self._body

        class _PagedClient:
            async def post(self, url, data=None, cookies=None, timeout=None):
                return _Resp({"code": 200, "total": 0, "data": pages[data["page"]]})

        monkeypatch.setattr(amro, "_audit_path", lambda: tmp_path / "audit.jsonl")
        monkeypatch.setattr(amro.time, "monotonic", lambda: 1e9)
        monkeypatch.setattr(amro.time, "sleep", lambda s: None)
        rows = _run(amro.fetch_all_pages(
            _PagedClient(), {}, "BM_TSK_LIST", {"baseCode": "KM01", "rows": 10}))
        assert len(rows) == 11


class TestQueryPluginRetry:
    """瞬态失败重试（2026-09-03 起）：超时/传输错误/5xx 重试，业务码/4xx 不重试，最终失败留审计"""

    def test_transient_timeout_retried_then_success(self, tmp_path):
        """首次超时 → 限速后重试成功：返回 body，审计只记成功行。"""
        calls = []

        class _Resp:
            status_code = 200

            def raise_for_status(self):
                pass

            def json(self):
                return {"code": 200, "data": []}

        class _FlakyClient:
            async def post(self, url, data=None, cookies=None, timeout=None):
                calls.append(1)
                if len(calls) == 1:
                    raise httpx.ReadTimeout("slow")
                return _Resp()

        body = _run(amro.query_plugin(_FlakyClient(), {}, "DA_ACREG_LIST", {"page": "1"}))
        assert body["code"] == 200
        assert len(calls) == 2
        lines = (tmp_path / "amro_audit.jsonl").read_text(encoding="utf-8").splitlines()
        assert len(lines) == 1 and json.loads(lines[0])["code"] == 200

    def test_persistent_timeout_fails_after_attempts_with_audit(self, tmp_path):
        """持续超时：重试耗尽后抛出，并留 code=-1 审计留痕（此前超时零痕迹）。"""
        calls = []

        class _DeadClient:
            async def post(self, url, data=None, cookies=None, timeout=None):
                calls.append(1)
                raise httpx.ReadTimeout("slow")

        with pytest.raises(httpx.ReadTimeout):
            _run(amro.query_plugin(_DeadClient(), {}, "DA_ACREG_LIST", {"page": "1"}))
        assert len(calls) == amro._RETRY_ATTEMPTS
        line = json.loads(
            (tmp_path / "amro_audit.jsonl").read_text(encoding="utf-8").splitlines()[-1])
        assert line["code"] == -1

    def test_session_expired_not_retried(self):
        """业务码 100（会话失效）不重试：单次外呼即抛。"""
        calls = []

        class _Resp:
            status_code = 200

            def raise_for_status(self):
                pass

            def json(self):
                return {"code": 100, "msg": "会话过期"}

        class _Client:
            async def post(self, url, data=None, cookies=None, timeout=None):
                calls.append(1)
                return _Resp()

        with pytest.raises(amro.AmroSessionExpired):
            _run(amro.query_plugin(_Client(), {}, "DA_ACREG_LIST", {}))
        assert len(calls) == 1

    def test_4xx_not_retried(self):
        """HTTP 4xx 不重试：单次外呼即抛。"""
        calls = []

        class _Resp:
            status_code = 404

            def raise_for_status(self):
                raise httpx.HTTPStatusError("not found", request=None, response=self)

            def json(self):
                return {}

        class _Client:
            async def post(self, url, data=None, cookies=None, timeout=None):
                calls.append(1)
                return _Resp()

        with pytest.raises(httpx.HTTPStatusError):
            _run(amro.query_plugin(_Client(), {}, "DA_ACREG_LIST", {}))
        assert len(calls) == 1


class TestInventoryReadonlyRouting:
    """库存查询必须经由通用只读调用器（白名单 + 审计），不可直连 AMRO。"""

    def test_inventory_writes_mm_audit(self, tmp_path):
        body = {"code": 200, "data": [
            {"swerk": "KM01", "clabs": 5, "meins": "EA", "maktx": "螺钉"},
        ]}
        client, _ = _make_client(body)
        _run(amro.query_kunming_stock(client, {"k": "v"}, "PN-1"))
        lines = (tmp_path / "amro_audit.jsonl").read_text(encoding="utf-8").splitlines()
        plugins = [json.loads(l)["plugin"] for l in lines]
        # 库存类型仅 "01" → 恰好一次 MM_PARTNUMBERCHAXUN_LIST 调用
        assert plugins.count("MM_PARTNUMBERCHAXUN_LIST") == 1

    def test_inventory_blocked_if_dropped_from_whitelist(self, monkeypatch):
        # 反向校验：白名单移除该端点时，库存查询被通用只读调用器拦截，零外呼
        monkeypatch.setattr(amro, "READONLY_PLUGINS", frozenset())
        client, _ = _make_client({"code": 200, "data": []})
        result = _run(amro.query_kunming_stock(client, {}, "PN-1"))
        assert result is None  # 被拦截，无任何库存数据
        assert client.data == {}  # 白名单外零外呼


# ---------- AMRO data:null 守卫（原 test_batch3_high H5） ----------
class TestAmroDataNull:
    def test_query_single_pn_handles_null_data(self, monkeypatch):
        async def fake_query_plugin(client, cookies, plugin, form, *, timeout=30):
            return {"code": 200, "data": None}

        monkeypatch.setattr(amro, "query_plugin", fake_query_plugin)

        class C:
            pass

        rows = asyncio.run(amro.query_single_pn(C(), {}, "PN-1", "01"))
        assert rows == []

    def test_query_single_pn_filters_non_dict_rows(self, monkeypatch):
        async def fake_query_plugin(client, cookies, plugin, form, *, timeout=30):
            return {"code": 200, "data": [{"swerk": "KM01"}, "junk", None]}

        monkeypatch.setattr(amro, "query_plugin", fake_query_plugin)
        rows = asyncio.run(amro.query_single_pn(object(), {}, "PN-1", "01"))
        assert rows == [{"swerk": "KM01"}]


class TestFetchAllPagesCompleteness:
    """v3.10.10：分页必须拉全；部分数据一律抛 AmroFetchIncomplete，不当全量返回。"""

    @staticmethod
    def _run_async(coro):
        return asyncio.run(coro)

    def test_complete_pull_returns_all_rows(self, monkeypatch):
        async def fake_query_plugin(client, cookies, plugin, form, *, timeout=30):
            if form["page"] == 1:
                return {"code": 200, "total": 3, "data": [{"i": 1}, {"i": 2}]}
            return {"code": 200, "total": 3, "data": [{"i": 3}]}

        monkeypatch.setattr(amro, "query_plugin", fake_query_plugin)
        rows = self._run_async(amro.fetch_all_pages(object(), {}, "TD_JC_SMJC_LIST", {"rows": 2}))
        assert [r["i"] for r in rows] == [1, 2, 3]

    def test_early_empty_page_before_total_raises(self, monkeypatch):
        async def fake_query_plugin(client, cookies, plugin, form, *, timeout=30):
            if form["page"] == 1:
                return {"code": 200, "total": 25, "data": [{"i": i} for i in range(10)]}
            return {"code": 200, "total": 25, "data": []}      # 提前空页

        monkeypatch.setattr(amro, "query_plugin", fake_query_plugin)
        with pytest.raises(amro.AmroFetchIncomplete) as exc:
            self._run_async(amro.fetch_all_pages(object(), {}, "TD_JC_SMJC_LIST", {"rows": 10}, max_pages=5))
        msg = str(exc.value)
        assert "分页未拉全" in msg and "10/25" in msg and "TD_JC_SMJC_LIST" in msg

    def test_max_pages_exhausted_with_total_raises(self, monkeypatch):
        async def fake_query_plugin(client, cookies, plugin, form, *, timeout=30):
            return {"code": 200, "total": 100, "data": [{"i": form["page"]}]}

        monkeypatch.setattr(amro, "query_plugin", fake_query_plugin)
        with pytest.raises(amro.AmroFetchIncomplete) as exc:
            self._run_async(amro.fetch_all_pages(object(), {}, "TD_JC_NRCJC_LIST", {"rows": 1}, max_pages=3))
        assert "3/100" in str(exc.value)

    def test_zero_total_exhausting_max_pages_raises(self, monkeypatch):
        async def fake_query_plugin(client, cookies, plugin, form, *, timeout=30):
            return {"code": 200, "total": 0, "data": [{"i": form["page"]}]}

        monkeypatch.setattr(amro, "query_plugin", fake_query_plugin)
        with pytest.raises(amro.AmroFetchIncomplete):
            self._run_async(amro.fetch_all_pages(object(), {}, "BM_TSK_LIST", {"rows": 1}, max_pages=2))

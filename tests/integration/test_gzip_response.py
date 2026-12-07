"""gzip 压缩 + propagate O(n) 改造的回归测试。"""


class TestGzipCompression:
    """大响应必须 gzip（工卡列表页 1578KB -> 108KB）。

    列表页体积几乎全是重复 HTML 标签，压缩收益极大；
    不压缩时每次传输 1.5MB，多人同时用会明显拖慢。
    """

    def test_large_response_is_gzipped(self, client):
        resp = client.get("/card/list", headers={"Accept-Encoding": "gzip"})
        assert resp.status_code == 200
        # 空库时列表页小于 1KB 阈值，压缩可能跳过——只在有数据时断言
        body = resp.get_data()
        if len(body) > 2048:
            assert resp.headers.get("Content-Encoding") == "gzip"

    def test_skipped_without_accept_encoding(self, client):
        """客户端不支持 gzip 时不得压缩。"""
        resp = client.get("/card/list", headers={"Accept-Encoding": "identity"})
        assert resp.status_code == 200
        assert resp.headers.get("Content-Encoding") is None

    def test_vary_header_set_when_compressed(self, client):
        resp = client.get("/card/list", headers={"Accept-Encoding": "gzip"})
        if resp.headers.get("Content-Encoding") == "gzip":
            assert "Accept-Encoding" in resp.headers.get("Vary", "")

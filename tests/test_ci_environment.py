"""CI 环境兼容性：不依赖本机 .access_code。"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))


class TestNoLocalCredentialDependency:
    """CI（GitHub Actions）没有 .access_code，测试不得依赖本机凭据。

    历史故障：test_export_category_survives_worker_crash 调用 export_category，
    内部 get_access_code() 在无凭据环境抛 SystemExit，导致 CI 失败而本地通过。
    """

    @staticmethod
    def _tool():
        import main as tool

        return tool

    def test_get_access_code_handles_empty_candidates(self, monkeypatch):
        """候选列表为空时应给友好提示，不能抛 IndexError。"""

        tool = self._tool()
        monkeypatch.delenv("AIRNAV_ACCESS_CODE", raising=False)
        monkeypatch.setattr(tool, "_access_code_candidates", list)
        with pytest.raises(SystemExit) as exc:
            tool.get_access_code()
        msg = str(exc.value)
        assert "未找到 AirNavX Access code" in msg
        assert "AIRNAV_ACCESS_CODE" in msg

    def test_get_access_code_reads_env(self, monkeypatch):
        """环境变量优先，便于 CI 注入。"""
        tool = self._tool()
        monkeypatch.setenv("AIRNAV_ACCESS_CODE", "from-env")
        assert tool.get_access_code() == "from-env"

    def test_export_category_does_not_require_local_file(self, monkeypatch, tmp_path):
        """export_category 的凭据必须可注入，不得读本机文件。"""
        tool = self._tool()
        monkeypatch.setattr(tool, "get_access_code", lambda: "ci-code")
        monkeypatch.setattr(tool, "_worker", lambda *a, **k: None)
        wl = {"package": "T", "reg": "B-1", "msn": "00001", "fsn": "001",
              "airnav_base": "http://127.0.0.1:1",
              "groups": [{"name": "G", "kind": "card", "manuals": [
                  {"type": "AMM", "chapter": "71-13-00-010-010-A", "label": "甲"}]}]}
        results, _, _ = tool.export_category(wl, tmp_path, concurrency=1,
                                             airnav_base=wl["airnav_base"])
        assert isinstance(results, list)

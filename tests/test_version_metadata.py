"""运行时版本、打包元数据与 AMRO UA 版本保持一致，避免发布漂移。"""

import re
from pathlib import Path

from reqman.config import VERSION
from reqman.services.connectors.amro import AMRO_USER_AGENT

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_pyproject_version_matches_runtime():
    pyproject = _read("pyproject.toml")
    match = re.search(r'^version\s*=\s*"([^"]+)"', pyproject, re.MULTILINE)
    assert match, "pyproject.toml 缺少 project.version"
    assert match.group(1) == VERSION


def test_amro_connector_user_agent_matches_runtime_version():
    assert AMRO_USER_AGENT == f"ReqMan/{VERSION} (AMRO read-only)"


def test_standalone_amro_scripts_user_agent_matches_runtime_version():
    pattern = r'AMRO_USER_AGENT\s*=\s*"ReqMan/([^"\s]+)\s*\(AMRO read-only\)"'
    for rel in ("scripts/amro_login.py", "scripts/amro_diag.py"):
        match = re.search(pattern, _read(rel))
        assert match, f"{rel} 缺少 AMRO_USER_AGENT 常量"
        assert match.group(1) == VERSION, f"{rel} 的 AMRO UA 版本未跟随 config.VERSION"

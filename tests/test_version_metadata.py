"""运行时版本与打包元数据保持一致，避免发布版本漂移。"""

import re
from pathlib import Path

from reqman.config import VERSION

ROOT = Path(__file__).resolve().parents[1]


def test_pyproject_version_matches_runtime():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version\s*=\s*"([^"]+)"', pyproject, re.MULTILINE)
    assert match, "pyproject.toml 缺少 project.version"
    assert match.group(1) == VERSION

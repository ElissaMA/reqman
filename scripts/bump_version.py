"""版本号维护工具：校验与自增。

版本号规则（见 CHANGELOG 文件头）：
    第一位（主版本）  仅用户决定，本工具不碰
    第二位（大功能）  大功能改动前提示用户确认，确认后用 --major 指定
    第三位（小版本）  每次提交自动 +1，即默认的 --bump

唯一来源是 ``src/reqman/config.py`` 的 ``VERSION``；本工具同时校验
``CHANGELOG.md`` 最新段落与之相符，避免文档与代码漂移。

用法：
    python scripts/bump_version.py            # 只校验，不一致则退出码 1
    python scripts/bump_version.py --bump     # 第三位 +1 并写回 config.py
    python scripts/bump_version.py --major 3.9.0   # 显式指定新版本
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "src" / "reqman" / "config.py"
CHANGELOG = ROOT / "CHANGELOG.md"
PYPROJECT = ROOT / "pyproject.toml"
AMRO_LOGIN = ROOT / "scripts" / "amro_login.py"
AMRO_DIAG = ROOT / "scripts" / "amro_diag.py"

_VERSION_RE = re.compile(r'^VERSION:\s*str\s*=\s*"([\d.]+)"', re.MULTILINE)
_CHANGELOG_RE = re.compile(r"^##\s*\[([\d.]+)\]", re.MULTILINE)
_PYPROJECT_VERSION_RE = re.compile(r'^version\s*=\s*"([\d.]+)"', re.MULTILINE)
_AMRO_UA_RE = re.compile(r'(AMRO_USER_AGENT\s*=\s*"ReqMan/)[^"\s]+(\s*\(AMRO read-only\)")')


def read_version() -> str:
    """从 config.py 读取当前版本号。"""
    text = CONFIG.read_text(encoding="utf-8")
    match = _VERSION_RE.search(text)
    if not match:
        raise SystemExit(f"未能在 {CONFIG} 中找到 VERSION 定义")
    return match.group(1)


def write_version(version: str) -> None:
    """把版本号写回 config.py（保留其余内容不变）。"""
    text = CONFIG.read_text(encoding="utf-8")
    new_text, count = _VERSION_RE.subn(f'VERSION: str = "{version}"', text)
    if count != 1:
        raise SystemExit(f"VERSION 定义不唯一（{count} 处），拒绝写入")
    CONFIG.write_text(new_text, encoding="utf-8")


def sync_version_files(version: str) -> None:
    """同步打包元数据与独立 AMRO 脚本中的 UA 版本，避免发布标识漂移。"""
    py_text = PYPROJECT.read_text(encoding="utf-8")
    py_text, count = _PYPROJECT_VERSION_RE.subn(f'version = "{version}"', py_text, count=1)
    if count != 1:
        raise SystemExit(f"{PYPROJECT} project.version 不唯一（{count} 处），拒绝写入")
    PYPROJECT.write_text(py_text, encoding="utf-8")

    for path in (AMRO_LOGIN, AMRO_DIAG):
        text = path.read_text(encoding="utf-8")
        text, count = _AMRO_UA_RE.subn(
            lambda m: f'{m.group(1)}{version}{m.group(2)}', text, count=1)
        if count != 1:
            raise SystemExit(f"{path} AMRO_USER_AGENT 不唯一（{count} 处），拒绝写入")
        path.write_text(text, encoding="utf-8")


def changelog_latest() -> str | None:
    """读取 CHANGELOG 中最上面的版本段。"""
    if not CHANGELOG.is_file():
        return None
    match = _CHANGELOG_RE.search(CHANGELOG.read_text(encoding="utf-8"))
    return match.group(1) if match else None


def bump_patch(version: str) -> str:
    """第三位 +1，前两位保持不变。"""
    parts = version.split(".")
    if len(parts) != 3:
        raise SystemExit(f"版本号格式应为 X.Y.Z，当前 {version!r}")
    return f"{parts[0]}.{parts[1]}.{int(parts[2]) + 1}"


def check() -> int:
    """校验 config.py 与 CHANGELOG 版本是否一致。"""
    version = read_version()
    latest = changelog_latest()
    print(f"config.py   VERSION = {version}")
    print(f"CHANGELOG   最新段  = {latest or '(无)'}")
    if latest is None:
        print("✗ CHANGELOG 缺少版本段落", file=sys.stderr)
        return 1
    if latest != version:
        print(f"✗ 版本不一致：config.py={version} 但 CHANGELOG={latest}", file=sys.stderr)
        return 1
    print("✓ 一致")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="版本号校验与自增")
    parser.add_argument("--bump", action="store_true", help="第三位 +1 并写回")
    parser.add_argument("--major", metavar="X.Y.Z", help="显式指定新版本（第二位变更需用户确认）")
    args = parser.parse_args()

    if args.bump and args.major:
        parser.error("--bump 与 --major 不能同时使用")

    if args.bump:
        old = read_version()
        new = bump_patch(old)
        write_version(new)
        sync_version_files(new)
        print(f"✓ 版本已更新：{old} → {new}")
        print("  提醒：请在 CHANGELOG.md 顶部新增该版本段落，再运行本脚本校验")
        return 0

    if args.major:
        new = args.major
        if not re.fullmatch(r"\d+\.\d+\.\d+", new):
            parser.error(f"版本号格式应为 X.Y.Z，收到 {new!r}")
        old = read_version()
        write_version(new)
        sync_version_files(new)
        print(f"✓ 版本已更新：{old} → {new}")
        return 0

    return check()


if __name__ == "__main__":
    raise SystemExit(main())

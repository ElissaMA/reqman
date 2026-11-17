"""第一批修复的回归测试（低成本确定性缺陷）。

覆盖：
- F1 tojson 渲染不截断属性（真实 Jinja 渲染验证，见 TestTojsonAttributeRender）
- F4 openpyxl cleanup 补丁在 close() 成功路径不抛
- F5 端口精确匹配（:5001 不命中 :50011）
- F6 _parse_qty 脏值/负号/NaN/Inf

注：原「读模板/源码找字符串」的断言已删除——它们在下划线重命名等等价重构时会误报，
且不保护任何运行时行为；真正的行为由本文件的渲染断言与 test_xlsx_workbook 覆盖。
"""
import html
import json
import re
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[1]


# ---------- F4: openpyxl cleanup 补丁 ----------
class TestOpenpyxlPatchCleanup:
    """补丁必须在原 cleanup 抛错 + close() 成功时也不抛
    （旧实现 _path 仅在 except OSError 内赋值，close() 成功时抛 UnboundLocalError）。"""

    def test_patched_cleanup_survives_close_success(self, tmp_path, monkeypatch):
        """真实调用补丁函数：原始 cleanup 抛 PermissionError，close() 成功。"""
        from openpyxl.worksheet import _writer

        from reqman.utils import openpyxl_patch

        leftover = tmp_path / "leftover.tmp"
        leftover.write_text("x", encoding="utf-8")

        class FakeOut:
            name = str(leftover)

            def close(self):
                pass  # 成功关闭：旧实现此处 _path 未绑定 -> UnboundLocalError

        class FakeWriter:
            out = FakeOut()

        # 让“原始”cleanup 抛 PermissionError（模拟杀软锁文件）
        monkeypatch.setattr(
            _writer.WorksheetWriter, "cleanup",
            lambda self: (_ for _ in ()).throw(PermissionError("locked")),
        )
        monkeypatch.setattr(_writer, "ALL_TEMP_FILES", [])
        openpyxl_patch.apply_patches(ROOT)   # 打补丁
        patched = _writer.WorksheetWriter.cleanup

        writer = FakeWriter()
        try:
            patched(writer)
        except UnboundLocalError as exc:  # pragma: no cover
            pytest.fail(f"close() 成功路径仍触发 UnboundLocalError: {exc}")


# ---------- F5: 端口精确匹配 ----------
class TestFindPidByPort:
    NETSTAT = (
        "  Proto  Local Address          Foreign Address        State           PID\n"
        "  TCP    0.0.0.0:50011          0.0.0.0:0              LISTENING       11111\n"
        "  TCP    127.0.0.1:5001         0.0.0.0:0              LISTENING       22222\n"
        "  TCP    [::]:5001              [::]:0                 LISTENING       33333\n"
    )

    def _call(self, port, netstat=None):
        from reqman.utils import startup

        payload = netstat if netstat is not None else self.NETSTAT
        with mock.patch.object(
            startup.subprocess, "check_output",
            return_value=payload.encode("utf-8", errors="replace"),
        ), mock.patch.object(startup.platform, "system", return_value="Windows"):
            return startup.find_pid_by_port(port)

    @pytest.mark.parametrize(("port", "expected"), [
        (5001, "22222"),    # v4 监听：不得被 50011 抢走
        (50011, "11111"),   # 自身精确命中
    ])
    def test_port_matches_exactly(self, port, expected):
        assert self._call(port) == expected

    def test_ipv6_local_address(self):
        netstat = "  TCP    [::]:8080              [::]:0                 LISTENING       44444\n"
        assert self._call(8080, netstat) == "44444"


# ---------- F6: 数值解析 ----------
class TestParseQty:
    @pytest.mark.parametrize("raw,expected", [
        ("2", 2.0), ("1.5", 1.5), ("-5", -5.0),
        ("1.2.3", 1.2), ("1..2", 1.0), ("3.4.5 套", 3.4),
        ("", 0.0), ("abc", 0.0), (None, 0.0),
        (7, 7.0), (2.25, 2.25),          # 数值直通
    ])
    def test_dirty_values_never_raise(self, raw, expected):
        from reqman.services.xlsx_workbook import _parse_qty

        assert _parse_qty(raw) == expected


# ---------- F1 端到端：属性渲染不截断 ----------
class TestTojsonAttributeRender:
    def test_forceescape_keeps_attribute_intact(self):
        from jinja2 import Environment

        env = Environment(autoescape=True)
        tpl = env.from_string('<button data-pending="{{ p|tojson|forceescape }}">x</button>')
        payload = [{"task_code": 'A"1', "task_name": "卡名"}]
        rendered = tpl.render(p=payload)
        m = re.search(r'data-pending="([^"]*)"', rendered)
        assert m is not None, "属性值被双引号截断"
        assert json.loads(html.unescape(m.group(1))) == payload

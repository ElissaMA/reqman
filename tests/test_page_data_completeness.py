"""页面展示位审计 —— 只保留契约测试无法替代的部分。

分层说明（2026-11 重构后）：
  - 基础层 tests/integration/test_render_contract.py：渲染值 vs 库值，
    覆盖「漏传参数 / 传错变量 / 引用错对象 / 键存在但值空」全部缺陷形态。
  - 本文件：只保留**详情弹窗模板的展示位**检查。
    弹窗由前端 JS 拼接，无法用 HTTP 响应断言内容渲染，只能确认模板含三个区块；
    数据正确性已由契约测试（接口返回 vs 库值）保证。
  - 专用层：各业务测试（撤销过滤、下载不重匹配、实例锁等）。

历史上本文件有 12 项「源码字符串存在性」检查，注入缺陷时全部假绿，
已按此结构精简为 3 项。
"""
from pathlib import Path

import pytest

TEMPLATES = Path(__file__).resolve().parents[1] / "src" / "reqman" / "templates"


def _read(rel: str) -> str:
    return (TEMPLATES / rel).read_text(encoding="utf-8")


class TestDetailModalBlocks:
    """详情弹窗必须含工具/航材/参考手册三块展示位，并读取对应数据字段。

    只验证「模板有位置且读对了字段」，不验证取值——取值由契约测试覆盖。
    """

    @pytest.mark.parametrize("page", ["cards/list.html", "cards/cancelled.html"])
    def test_card_detail_has_all_blocks(self, page):
        source = _read(page)
        for block in ("工具清单", "航材清单", "参考手册"):
            assert block in source, f"{page} 详情弹窗缺少「{block}」区块"
        for field in ("d.tools", "d.materials", "d.manuals"):
            assert field in source, f"{page} 详情弹窗未读取 {field}"

    def test_set_detail_has_all_blocks(self):
        source = _read("cards/sets.html")
        for block in ("共用工具清单", "共用航材清单", "共用参考手册"):
            assert block in source, f"sets.html 详情弹窗缺少「{block}」区块"
        for field in ("d.tools", "d.materials", "d.manuals"):
            assert field in source, f"sets.html 详情弹窗未读取 {field}"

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


JS_DIR = Path(__file__).resolve().parents[1] / "src" / "reqman" / "static" / "js"


def _detail_js() -> str:
    """详情渲染已统一到 detail.js（各清单页与日志页共用同一份）。"""
    return (JS_DIR / "detail.js").read_text(encoding="utf-8")


class TestDetailModalBlocks:
    """详情渲染必须含工具/航材/参考手册三块展示位，并读取对应数据字段。

    只验证「有位置且读对了字段」，不验证取值——取值由契约测试覆盖。
    渲染统一在 static/js/detail.js，故检查该模块而非各页模板。
    """

    @pytest.mark.parametrize("field", ["d.tools", "d.materials", "d.manuals"])
    def test_card_detail_reads_fields(self, field):
        assert field in _detail_js(), f"工卡详情未读取 {field}"

    @pytest.mark.parametrize("block", ["工具清单", "航材清单", "参考手册"])
    def test_card_detail_has_blocks(self, block):
        assert block in _detail_js(), f"工卡详情缺少「{block}」区块"

    def test_set_detail_has_blocks(self):
        source = _detail_js()
        for block in ("共用工具清单", "共用航材清单", "共用参考手册"):
            assert block in source, f"工卡组详情缺少「{block}」区块"

    def test_aircraft_detail_has_fields(self):
        source = _detail_js()
        for label in ("飞机号", "机型", "发动机", "FSN", "MSN", "APU"):
            assert label in source, f"飞机详情缺少「{label}」"

    def test_cancelled_info_block(self):
        """作废卡详情必须显示作废信息，否则与正常卡无法区分。"""
        source = _detail_js()
        assert "作废信息" in source
        assert "cancelled_at" in source

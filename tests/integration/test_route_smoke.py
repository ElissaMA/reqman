"""第二层：路由冒烟 —— 所有 GET 路由必须能渲染（无 500、无空响应）。

为什么需要这一层：
  「改了路由忘改模板」或「模板引用不存在的变量」会在渲染期抛 500，
  这类异常与具体业务无关，逐页手写测试既冗余又易漏。
  本文件扫描全部 GET 路由自动生成用例——新增路由无需新增测试。

与其它层的关系：
  - 基础层 test_render_contract.py：验证渲染出的**数据值**正确
  - 本层：验证页面**能打开**（捕获渲染期异常）
  - 专用层：业务分支逻辑
"""
import re
from pathlib import Path

import pytest

BLUEPRINTS = Path(__file__).resolve().parents[2] / "src" / "reqman" / "blueprints"


def _get_routes() -> list[tuple[str, str]]:
    """扫描所有蓝图，返回可 GET 的 (rule, endpoint) 列表。"""
    routes: list[tuple[str, str]] = []
    for path in sorted(BLUEPRINTS.rglob("*_bp.py")) + sorted(BLUEPRINTS.glob("*_bp.py")):
        source = path.read_text(encoding="utf-8")
        for match in re.finditer(
                r'@\w+_bp\.route\(\s*["\']([^"\']+)["\']'
                r'(?:\s*,\s*methods=\[([^\]]*)\])?', source):
            rule, methods = match.group(1), match.group(2) or ""
            if "POST" in methods and "GET" not in methods:
                continue
            if "<" in rule:
                continue          # 带参路由需具体数据，由契约测试覆盖
            routes.append((rule, ""))
    return sorted(set(routes))


ROUTES = _get_routes()


@pytest.mark.parametrize("rule", [r for r, _ in ROUTES], ids=[r[0] for r in ROUTES])
def test_get_route_renders_without_error(client, rule):
    """每个无参 GET 页面都应正常渲染；500 说明模板/视图引用了不存在的变量。"""
    resp = client.get(rule)
    assert resp.status_code < 500, (
        f"{rule} 渲染失败（{resp.status_code}）——通常是模板引用了视图未传入的变量")
    assert resp.data, f"{rule} 返回空响应"


def test_route_scan_found_pages():
    """守卫：扫描失效（如目录改名）时本层不能静默变成零用例。"""
    assert len(ROUTES) >= 8, f"仅扫描到 {len(ROUTES)} 个 GET 路由，扫描逻辑可能失效"

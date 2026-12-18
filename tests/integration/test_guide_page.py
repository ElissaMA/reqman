"""站内操作说明页（/guide）与左上「操作说明」入口：渲染契约。

只断言真实渲染结果：模块顺序、工具包优先、AMRO 导入为主/上传备用、参考手册输出为文件夹、
版本号与配置动态跟随、入口在所有页面可见并正确高亮。
"""
import re

import pytest

from reqman import config as reqman_config
from reqman.services import manual_chapter


def _html(client, path="/guide") -> str:
    resp = client.get(path)
    assert resp.status_code == 200, f"{path} 返回 {resp.status_code}"
    return resp.get_data(as_text=True)


def _guide_tag(html: str) -> str:
    m = re.search(r'<a id="guideEntryLink"[^>]*>', html)
    assert m, "页面缺少 #guideEntryLink 操作说明入口"
    return m.group(0)


class TestGuideContent:
    def test_title_and_version_rendered(self, client, app):
        html = _html(client)
        assert re.search(r"<h1[^>]*>操作说明</h1>", html)
        assert f"适用版本 v{app.config['VERSION']}" in html
        assert "新同事" not in html and "新手" not in html

    def test_toolkit_setup_is_first_then_module_order(self, client):
        """页面顺序：工具包配置置顶 → 流程速览 → 参考手册 → 工具/航材清单 → 数据查看与编辑 → 速查/FAQ。"""
        html = _html(client)
        mods = re.findall(r'data-guide-module="([^"]+)"', html)
        assert mods == ["manuals", "lists", "data", "faq"]
        idx = {
            "setup": html.index('data-guide-block="setup"'),
            "flow": html.index('data-guide-block="flow"'),
            "manuals": html.index('data-guide-module="manuals"'),
            "lists": html.index('data-guide-module="lists"'),
            "data": html.index('data-guide-module="data"'),
            "faq": html.index('data-guide-module="faq"'),
        }
        assert idx["setup"] < idx["flow"] < idx["manuals"] < idx["lists"] < idx["data"] < idx["faq"]
        # 置顶配置块在页面主标题之后、所有模块之前
        assert html.index("<h1") < idx["setup"]

    def test_toolkit_setup_steps_shared_at_top_and_in_manual_module(self, client):
        html = _html(client)
        # 同一 include 渲染两处：页首置顶 + 参考手册「首次配置」
        assert html.count('class="guide-steps guide-toolkit-steps"') == 2
        setup = html[html.index('data-guide-block="setup"'):html.index('data-guide-block="flow"')]
        for needle in ("先做这一步：首次配置工具包", "配置工具包", "reqman_toolkit_setup.zip",
                       "register_protocol.bat", "固定目录", "换电脑", "AMRO 一键登录", "参考手册导出",
                       "/toolkit/setup-package"):
            assert needle in setup, f"置顶工具包配置块缺少：{needle}"
        manual = html[html.index('data-guide-module="manuals"'):html.index('data-guide-module="lists"')]
        for needle in ("下载配置工具包", "解压到固定目录", "register_protocol.bat"):
            assert needle in manual, "参考手册模块的首次配置未复用工具包步骤"
        # 模块 1 内小节顺序：录入 → 首次配置 → 导出
        entry = manual.index('id="guide-manual-entry"')
        setup_i = manual.index('id="guide-manual-setup"')
        export = manual.index('id="guide-manual-export"')
        assert entry < setup_i < export

    def test_manual_output_is_desktop_folder_not_zip(self, client):
        html = _html(client)
        manual = html[html.index('data-guide-module="manuals"'):html.index('data-guide-module="lists"')]
        assert "导出结果：桌面上的一个文件夹" in manual
        assert "不打包 ZIP" in manual and "只输出文件夹" in manual
        assert "同名 ZIP" not in html
        for needle in ("定检参考手册（B-机号 描述 专业）", "&lt;日期&gt;",
                       "_manifest.csv", "_failed.log", "&lt;标题&gt;_附件/", "_error_", "TAIL NUMBER - MSN - FSN"):
            assert needle in manual, f"参考手册输出说明缺少：{needle}"
        # 工具包相关不再出现已废弃的独立手册安装包名
        assert "airnav_manuals_setup.zip" not in html

    def test_work_package_amro_import_primary_upload_backup(self, client):
        html = _html(client)
        flow = html[html.index('data-guide-block="flow"'):html.index('data-guide-module="manuals"')]
        assert "主方式" in flow and "从 AMRO 查询工作包" in flow and "查询工作包" in flow
        assert "备用" in flow and "上传工作清单" in flow
        assert flow.index("主方式") < flow.index("备用")
        assert "重新匹配" in flow and "上传并匹配" in flow
        lists = html[html.index('data-guide-module="lists"'):html.index('data-guide-module="data"')]
        assert "主方式" in lists and "从 AMRO 查询工作包" in lists and "备用" in lists and "上传工作清单" in lists
        assert lists.index("主方式") < lists.index("备用")

    def test_module_operation_copy_present(self, client):
        html = _html(client)
        manuals = html[html.index('data-guide-module="manuals"'):html.index('data-guide-module="lists"')]
        for needle in ("新增手册", "下载参考手册", "0 条置灰", "章节号要填完整", "同类型、同章节号自动去重"):
            assert needle in manuals, f"参考手册缺少：{needle}"
        lists = html[html.index('data-guide-module="lists"'):html.index('data-guide-module="data"')]
        for needle in ("下载工具借用清单", "下载开封航化借用清单", "工具借用清单", "开封航化借用清单",
                       "检查有问题领用", "检查有问题领用", "开封航化", "撤销工卡", "重新匹配"):
            assert needle in lists, f"工具/航材清单缺少：{needle}"
        data_sec = html[html.index('data-guide-module="data"'):html.index('data-guide-module="faq"')]
        for needle in ("新增工卡", "保存工卡", "保存修改", "重置确认", "确认无工具", "确认无航材",
                       "引用工卡数据", "改版原因 / 修订内容只读", "新增工卡组", "以工卡组为准",
                       "查询飞机数据", "作废工卡", "恢复", "彻底删除", "操作日志"):
            assert needle in data_sec, f"数据查看与编辑缺少：{needle}"

    def test_manual_types_and_usage_types_rendered_from_sources(self, client):
        html = _html(client)
        for mtype, label in manual_chapter.TYPE_LABEL.items():
            assert f'<span class="guide-type-pill">{label}</span>' in html
            assert manual_chapter.TYPE_PLACEHOLDER[mtype] in html
        for usage in reqman_config.USAGE_TYPES:
            assert usage in html, f"使用类型未渲染：{usage}"


class TestGuideFollowsConfig:
    def test_version_badge_follows_app_config(self, client, app, monkeypatch):
        """版本号不硬编码：改 app.config['VERSION'] 后页面自动显示新版本。"""
        monkeypatch.setitem(app.config, "VERSION", "9.9.9")
        html = _html(client)
        assert "适用版本 v9.9.9" in html
        assert "v9.9.9" in html

    def test_usage_types_follow_config(self, client, monkeypatch):
        monkeypatch.setattr(reqman_config, "USAGE_TYPES", [*reqman_config.USAGE_TYPES, "培训测试使用类型X"])
        html = _html(client)
        assert "培训测试使用类型X" in html

    def test_manual_types_follow_manual_chapter(self, client, monkeypatch):
        labels = dict(manual_chapter.TYPE_LABEL)
        labels["AMM"] = "AMM培训测试名"
        placeholders = dict(manual_chapter.TYPE_PLACEHOLDER)
        placeholders["AMM"] = "71-TEST-00-000-000-X"
        monkeypatch.setattr(manual_chapter, "TYPE_LABEL", labels)
        monkeypatch.setattr(manual_chapter, "TYPE_PLACEHOLDER", placeholders)
        html = _html(client)
        assert '<span class="guide-type-pill">AMM培训测试名</span>' in html
        assert "71-TEST-00-000-000-X" in html


class TestGuideEntry:
    @pytest.mark.parametrize("path", ["/upload", "/card/list", "/card/sets", "/card/aircraft", "/inventory", "/card/logs"])
    def test_entry_visible_under_brand_on_all_pages(self, client, path):
        html = _html(client, path)
        brand = html[html.index('<div class="side-brand">'):html.index('<div class="side-nav-body">')]
        assert 'id="guideEntryLink"' in brand and 'href="/guide"' in brand and "操作说明" in brand
        assert brand.index('class="brand-home"') < brand.index('id="guideEntryLink"'), "入口应位于品牌标题下方"
        tag = _guide_tag(html)
        assert 'aria-current="page"' not in tag and " active" not in tag

    def test_guide_page_marks_entry_active_and_context_title(self, client):
        html = _html(client)
        tag = _guide_tag(html)
        assert 'class="side-guide-link active"' in tag and 'aria-current="page"' in tag
        assert '<div class="context-title">操作说明</div>' in html

    def test_side_link_menu_count_unchanged(self, client):
        html = _html(client)
        # 原侧栏菜单项仍为 8 个（数据管理折叠钮 + 4 子页 + 工作包/库存查询/操作日志）
        assert len(re.findall(r'class="side-link(?:[ "])', html)) == 8
        # 操作说明入口是独立按钮样式，不混入 .side-link
        assert 'class="side-link' not in _guide_tag(html)

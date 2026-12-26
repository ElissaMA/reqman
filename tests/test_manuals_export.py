"""参考手册导出：URL 清洗、专业聚合、协议解析、配置包（不访问网络）。"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))

AIRNAV = "http://tp3.sichuanair.com:8000/airnavx/document/802491_SGML_C/toc"
WC_DIRTY = ("wc=actype:A318;actype:A319;actype:A320;actype:A321;"
            "customization:CSC;doctype:AMM;tailNumber:N6540")


# ---------- URL 清洗 ----------

class TestManualsServiceSinglePass:
    """H5/M6/M7/M8：单次遍历、无死代码、撤销统一过滤。"""

    @staticmethod
    def _store(tmp_path):
        from reqman.models.json_store import JsonStore

        return JsonStore(str(tmp_path / "m.json"))

    def test_dead_helpers_removed(self):
        import reqman.services.manuals_service as mod

        assert not hasattr(mod, "_entry"), "_entry 死代码应删除"
        src = (Path(mod.__file__)).read_text(encoding="utf-8")
        assert "cards_by_code" not in src, "未使用的索引应删除"

    def test_collect_all_reads_sets_once(self, tmp_path, monkeypatch):
        """summary 5 个专业共享一次扫描：get_all_sets 只调用一次。"""
        from reqman.services import manuals_service

        store = self._store(tmp_path)
        store.add("C1", "卡1", "发动机")
        calls = {"n": 0}
        original = store.get_all_sets

        def counted():
            calls["n"] += 1
            return original()

        monkeypatch.setattr(store, "get_all_sets", counted)
        pkg = {"matched": [{"task_code": "C1", "category": "发动机",
                            "manuals": [{"type": "AMM", "chapter": "71-13-00-010-010-A", "label": ""}]}]}
        result = manuals_service.summary(store, pkg)
        assert calls["n"] == 1, f"应为单次读取，实际 {calls['n']} 次"
        assert result["发动机"] == 1

    def test_without_cancelled_is_shared_entry(self):
        """H6：撤销过滤统一走 without_cancelled，各处不再各写一遍。"""
        from reqman.services.work_package_matcher import without_cancelled

        items = [{"task_code": "A"}, {"task_code": "B", "condition": "D"}]
        assert [i["task_code"] for i in without_cancelled(items)] == ["A"]
        assert without_cancelled(None) == []


class TestAirnavBaseConfig:
    """AirNavX 站点地址单一来源：表单校验前缀、服务器下发、本地工具登录入口必须一致。

    实测前提：直接打开文档 URL 同样被 Access code 拦截，登录必须走站点根地址，
    因此本地工具不能省掉登录入口，该地址也不能与校验前缀分叉。
    """

    def test_base_url_normalized(self):
        """AirNavX 站点根地址须去掉尾部斜杠（本地工具拼接路径时依赖此约定）。"""
        from reqman import config

        assert not config.AIRNAV_BASE_URL.endswith("/")

    def test_server_delivers_airnav_base_to_local_tool(self, monkeypatch, tmp_path):
        """服务器下发值优先于命令行与兜底常量（集成断言见 integration/test_inventory_api.py）。"""
        import main as tool

        seen = {}

        def fake_export(worklist, out_dir, headed=False, airnav_base="",
                        concurrency=3, force=False):
            seen["base"] = airnav_base
            return [], [], 0.0

        monkeypatch.setattr(tool, "fetch_worklist", lambda *a: {
            "package": "p", "reg": "B-1", "msn": "1", "fsn": "2",
            "airnav_base": "http://server.example.com/airnavx",
            "groups": [{"name": "G", "manuals": []}]})
        monkeypatch.setattr(tool, "export_category", fake_export)
        monkeypatch.setattr("sys.argv", [
            "main.py", "--server", "http://127.0.0.1:1", "--package", "p",
            "--category", "发动机", "--out", str(tmp_path),
            "--airnav-base", "http://cli.example.com/airnavx"])
        tool.main()
        assert seen.get("base") == "http://server.example.com/airnavx", \
            f"应优先服务器下发值，实际 {seen}"


class TestAccessCodeLocation:
    """凭据查找不得依赖固定上溯层级。

    2026-11 缺陷：REPO = parents[2] 在仓库内正确（tools/airnav_pdf/main.py），
    但配置包解压后 main.py 就在包根，parents[2] 直接 IndexError，
    用户看到的是崩溃而非「请放置 .access_code」。
    """

    @staticmethod
    def _tool():
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import main as tool

        return tool

    def test_no_fixed_parents_index(self):
        """源码不得再用 parents[N] 定位根目录。"""
        src = (ROOT / "tools" / "airnav_pdf" / "main.py").read_text(encoding="utf-8")
        code = "\n".join(line for line in src.splitlines()
                         if not line.lstrip().startswith("#"))
        # 允许 parents[1]（取服务目录），但不得用 parents[2]+ 固定上溯
        assert "parents[2]" not in code and "parents[3]" not in code, \
            "存在 parents[2]+ 固定上溯（配置包内会越界）"
        assert "TOOL_DIR" in code

    def test_candidates_cover_package_root_and_repo(self):
        """候选路径需同时覆盖「配置包根目录」与「仓库根」。"""
        tool = self._tool()
        cands = [str(p) for p in tool._access_code_candidates()]
        # 包根：脚本同目录
        assert str(tool.TOOL_DIR) in cands[0]
        # 仓库根：由 ROOT 推导，不能硬编码本机目录名（CI 检出目录名不同）
        assert str(ROOT / ".access_code") in cands, f"未覆盖仓库根 {ROOT}：{cands}"

    def test_env_var_wins(self, monkeypatch):
        tool = self._tool()
        monkeypatch.setenv("AIRNAV_ACCESS_CODE", "from-env")
        assert tool.get_access_code() == "from-env"

    def test_reads_file_from_tool_dir(self, monkeypatch, tmp_path):
        """凭据与 main.py 同目录时可读到（配置包场景）。"""
        tool = self._tool()
        monkeypatch.delenv("AIRNAV_ACCESS_CODE", raising=False)
        secret = tmp_path / ".access_code"
        secret.write_text("tool-dir-code", encoding="utf-8")
        monkeypatch.setattr(tool, "TOOL_DIR", tmp_path)
        assert tool.get_access_code() == "tool-dir-code"

    def test_missing_gives_actionable_error(self, monkeypatch, tmp_path):
        """文件全部缺失时回退内置公开码，保证配置包解压即用（不再报错）。"""
        tool = self._tool()
        monkeypatch.delenv("AIRNAV_ACCESS_CODE", raising=False)
        monkeypatch.setattr(tool, "TOOL_DIR", tmp_path / "empty")
        monkeypatch.setattr(tool, "_access_code_candidates", list)
        assert tool.get_access_code() == tool.BUILTIN_ACCESS_CODE


class TestManualPageCompatibility:
    """不同手册页类型的就绪判据与打印流程（2026-11 实测校准）。

    302S 机体 3 份手册：SHEET（插图页）、AMM（任务页）、IPC（部件页）。
    此前三类都会「页面未就绪」或「PRINT_HTML_EMPTY」。
    """

    @staticmethod
    def _mod():
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import browser as mod

        return mod

    def test_ready_js_accepts_figure_pages(self):
        """就绪判据不能只认 `TASK xx-xx`：插图页编号形如 Figure 21-52-23-…"""
        ready = self._mod().READY_JS
        assert "Figure" in ready, "插图页（SHEET/IPC）会被误判未就绪"
        assert "hasBody" in ready, "缺少正文长度下限，登录页可能误判就绪"

    def test_native_print_channel_used(self):
        """2026-12 起改用浏览器原生打印（popup.pdf），不再打桩捕获 window.open。"""
        mod = self._mod()
        src = __import__("inspect").getsource(mod.print_document_pdf)
        assert "expect_popup" in src, "应通过 popup 事件接收打印窗口"
        assert "pdf(" in src, "应对 popup 调用 pdf()"
        # 旧的打桩捕获层已移除
        assert not hasattr(mod, "print_capture"), "旧捕获函数应已删除"
        assert not hasattr(mod, "INLINE_JS"), "旧图片内联层应已删除"

    def test_no_manual_menu_click(self):
        """不得臆造「Direct Print 下拉菜单」：ENABLE_PDF_BASKET=false 时无此交互。"""
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import browser as mod

        assert not hasattr(mod, "CLICK_DIRECT_PRINT_JS"), \
            "该菜单是 PDF basket 的隐藏 DOM，非正常打印流程"

    def test_select_aircraft_skips_when_header_matches(self):
        """地址已带 tailNumber 时页眉即为目标机号，不得再操作下拉。

        实测：在 IPC 页操作适用性控件会破坏页面状态，随后捕获为空。
        """
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import inspect

        import browser as mod

        src = inspect.getsource(mod.select_aircraft)
        assert "read_header(page)" in src, "缺少页眉预检"
        assert src.index("read_header") < src.index("listbox"), "预检必须在操作下拉之前"


class TestOutputFolderOnly:
    """产物直接输出文件夹，不打包 ZIP（2026-11 按用户要求调整）。"""

    def test_main_writes_folder_not_zip(self):
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import inspect

        import main as tool

        src = inspect.getsource(tool.main)
        assert "make_zip" not in src, "不应再打包 ZIP"
        assert "_unique_dir" in src, "应创建带时间后缀的目录避免覆盖"
        assert "mkdtemp" not in src, "不再需要暂存目录"

    def test_zip_helper_removed(self):
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import main as tool

        assert not hasattr(tool, "make_zip")
        assert not hasattr(tool, "pdf_name_from_url"), "旧 URL 命名函数应已删除"



class TestOutputNaming:
    """文件夹用中文标题、PDF 用参考手册备注。"""

    @staticmethod
    def _mod():
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import main as tool

        return tool

    def test_unique_pdf_dedupes_same_name(self, tmp_path):
        tool = self._mod()
        first = tool._unique_pdf(tmp_path, "同名")
        first.write_text("x", encoding="utf-8")
        second = tool._unique_pdf(tmp_path, "同名")
        assert second.name == "同名_2.pdf"

    def test_unique_dir_adds_time_suffix(self, tmp_path):
        tool = self._mod()
        base = tmp_path / "定检参考手册（B-302S 32A 机体）2026-11-28"
        base.mkdir()
        other = tool._unique_dir(base)
        assert other != base and not other.exists()


class TestRunSummary:
    """结束时显示手册数量、总用时、平均用时。"""

    @staticmethod
    def _mod():
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import main as tool

        return tool

    def test_duration_formatting(self):
        tool = self._mod()
        assert tool._fmt_duration(45) == "45 秒"
        assert tool._fmt_duration(65) == "1 分 5 秒"
        assert tool._fmt_duration(120) == "2 分"
        assert tool._fmt_duration(3700).startswith("1 小时")

    def test_summary_prints_counts_and_times(self):
        import inspect

        src = inspect.getsource(self._mod().main)
        for token in ("手册数量", "总用时", "平均用时"):
            assert token in src, f"缺少统计输出：{token}"


class TestToolkitWindowKeepsOpen:
    """配置包窗口不自动关闭，需手动按键退出。"""

    def test_start_manuals_bat_uses_pause(self):
        import io
        import sys
        import zipfile

        sys.path.insert(0, str(ROOT / "src"))
        from reqman.services.toolkit_package import build_toolkit

        zf = zipfile.ZipFile(io.BytesIO(build_toolkit("http://x")))
        bat = zf.read("start_manuals.bat").decode("utf-8")
        assert "pause >nul" in bat, "窗口应停留等待手动关闭"
        assert "timeout /t" not in bat, "不应再自动关闭"


class TestBatchScriptsAsciiOnly:
    """BAT 必须只含 ASCII（2026-11 实测：中文 Windows 下会报命令不识别）。

    根因：服务器以 UTF-8 无 BOM 写出，chcp 65001 在脚本开始后才生效，
    cmd 解析 `if ... echo [中文]` 时按 936 解码错位，残片被当成命令执行，
    典型报错：'出未完成]' is not recognized as an internal or external command。
    纯 ASCII 在 936/65001/437 三种代码页下实测均正常。
    """

    @staticmethod
    def _bats() -> dict[str, str]:
        import io
        import sys
        import zipfile

        sys.path.insert(0, str(ROOT / "src"))
        from reqman.services.toolkit_package import build_toolkit

        zf = zipfile.ZipFile(io.BytesIO(build_toolkit("http://x")))
        return {
            name: zf.read(name).decode("utf-8")
            for name in zf.namelist()
            if name.endswith(".bat")
        }

    def test_no_non_ascii_in_bats(self):
        for name, text in self._bats().items():
            bad = [(i + 1, line.strip()) for i, line in enumerate(text.splitlines())
                   if any(ord(ch) > 127 for ch in line)]
            assert not bad, f"{name} 含非 ASCII（GBK 下会解析错位）：{bad[:3]}"

    def test_no_chinese_in_echo_lines(self):
        """echo 行尤其危险：错位残片会被 cmd 当命令执行。"""
        for name, text in self._bats().items():
            for i, line in enumerate(text.splitlines(), 1):
                lowered = line.strip().lower()
                if lowered.startswith(("echo", "if")) and "rem" not in lowered:
                    assert all(ord(ch) < 128 for ch in line), \
                        f"{name}:{i} echo/if 行含非 ASCII"

    def test_start_manuals_has_error_notice(self):
        """失败分支要有可见提示（英文），不能静默退出。"""
        bat = self._bats()["start_manuals.bat"]
        assert "[NOTICE]" in bat or "[ERROR]" in bat


class TestSearchRetryStrategy:
    """检索重试与导出通道（2026-12 改用原生打印后）。"""

    def test_retries_search_on_transient_failure(self):
        """批量导出需对导航竞争等瞬时失败重试。"""
        import inspect
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import main as tool

        src = inspect.getsource(tool._export_one)
        # 现为 3 次尝试：第 2 次原地重搜、第 3 次重载（详见 TestSearchResilience）
        assert "for attempt in range(1, 4)" in src, "搜索打开缺少重试"
        assert "search_document" in src
        assert "已重试 3 次" in src, "失败信息应说明重试次数与末次耗时"


class TestManualChapterValidation:
    """章节号归一化与类型校验（2026-12 改为存章节号后新增）。

    实测数据来自真实 V2500 Excel：41 条中 TASK 34 条、FIG 7 条，
    且存在 "FIG . 72-31-12-80"（点号前有空格）这类脏格式。
    """

    @staticmethod
    def _mod():
        import sys

        sys.path.insert(0, str(ROOT / "src"))
        from reqman.services import manual_chapter

        return manual_chapter

    def test_normalize_strips_prefix_and_spaces(self):
        m = self._mod()
        assert m.normalize_chapter("TASK 71-13-00-010-010-A") == "71-13-00-010-010-A"
        assert m.normalize_chapter("FIG. 24-21-51-81B") == "24-21-51-81B"
        assert m.normalize_chapter("FIG . 72-31-12-80") == "72-31-12-80"
        assert m.normalize_chapter("  71-13-00-010-010-a ") == "71-13-00-010-010-A"

    def test_detect_type_from_text(self):
        m = self._mod()
        assert m.detect_type("TASK 71-13-00-010-010-A") == "AMM"
        assert m.detect_type("FIG. 24-21-51-81B") == "IPC"
        assert m.detect_type("71-13-00-010-010-A") == "AMM"
        assert m.detect_type("24-21-51-81B") == "IPC"
        assert m.detect_type("乱码") == ""

    def test_validate_only_basic_rules(self):
        """四类统一只做基本校验，不再限定具体格式。"""
        m = self._mod()
        # 真实编号形态必须放行（含「字母+序号」后缀，如 A01）
        for value, kind in (("71-13-00-010-010-A", "AMM"),
                            ("27-50-00-866-008-A01", "AMM"),
                            ("24-21-51-81B", "IPC"),
                            ("NAS1149F0332P", "PNR"),
                            ("245512-5", "PNR-IPC")):
            ok, msg = m.validate_chapter(value, kind)
            assert ok, f"{value} 应通过 {kind}，实际：{msg}"

        # 类型与编号不再强绑定：选错类型也能存（导出时由首条匹配兜底）
        ok, _ = m.validate_chapter("24-21-51-81B", "AMM")
        assert ok

        # 基本边界仍要拦住明显无效输入
        assert not m.validate_chapter("", "AMM")[0]
        assert not m.validate_chapter("AB", "AMM")[0]
        assert not m.validate_chapter("X" * 51, "AMM")[0]
        assert not m.validate_chapter("a\tb", "AMM")[0]
        assert not m.validate_chapter("---", "AMM")[0]

    def test_search_keyword_prefixes(self):
        m = self._mod()
        assert m.search_keyword("71-13-00-010-010-A", "AMM") == "TASK 71-13-00-010-010-A"
        assert m.search_keyword("24-21-51-81B", "IPC") == "FIG. 24-21-51-81B"

    def test_result_matches_rejects_wrong_doc(self):
        """首条结果必须同时含类型标识与章节号，否则视为错配。"""
        m = self._mod()
        assert m.result_matches(
            "AMM 32-42-27-000-001-A - Removal of the Brake", "32-42-27-000-001-A", "AMM")
        assert m.result_matches(
            "IPC-MF FIG. 24-21-51-81B - IDG", "24-21-51-81B", "IPC")
        # 截断章节号会搜到 AWM——必须拒绝
        assert not m.result_matches(
            "AWM 32-42-27 P 0002 - BSCU", "32-42-27-000-001-A", "AMM")
        assert not m.result_matches(
            "TEM Tool 98F21001004001", "21-52-41", "IPC")

    def test_parse_typed_manuals_dedupes(self):
        m = self._mod()
        out, err, _ = m.parse_typed_manuals(
            ["AMM", "AMM", "IPC"],
            ["71-13-00-010-010-A", "71-13-00-010-010-A", "24-21-51-81B"],
            ["a", "b", "c"])
        assert not err
        assert len(out) == 2                      # 同章节号只留一条
        assert out[0]["type"] == "AMM"
        assert out[1]["type"] == "IPC"

    def test_parse_reports_bad_format(self):
        m = self._mod()
        _, err, field = m.parse_typed_manuals(["AMM"], ["乱码"], [""])
        assert err and field == "manual_chapter"


class TestExportAttachmentsAndResume:
    """附件带出与断点续传（2026-12 新增）。"""

    @staticmethod
    def _main():
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import main as tool

        return tool

    def test_attachment_name_strips_comment_prefix(self):
        tool = self._main()
        got = tool._attachment_name("AIRLINE COMMENT - EB-A320-32-2021-005-R1")
        assert got == "EB-A320-32-2021-005-R1"
        got = tool._attachment_name("AIRLINE COMMENT - MT-MULT-32-2020-001R0")
        assert got == "MT-MULT-32-2020-001R0"

    def test_resume_checks_disk_before_browser(self):
        """断点续传必须先做磁盘预检，全部已存在时不启动浏览器。"""
        import inspect

        src = inspect.getsource(self._main().export_category)
        assert "磁盘预检" in src or "pre_skipped" in src
        assert "待导出" in src, "缺少跳过提示"

    def test_reports_written(self, tmp_path):
        tool = self._main()
        results = [
            {"type": "AMM", "chapter": "71-13-00-010-010-A", "label": "手册A",
             "file": "组/手册A.pdf", "size": 2048, "attachments": 2,
             "status": "ok", "ms": 5000, "err": ""},
            {"type": "IPC", "chapter": "24-21-51-81B", "label": "手册B",
             "file": "组/手册B.pdf", "size": 0, "attachments": 0,
             "status": "fail", "ms": 0, "err": "搜索无结果"},
        ]
        tool._write_reports(tmp_path, results)
        manifest = (tmp_path / "_manifest.csv").read_text(encoding="utf-8")
        assert manifest.startswith("\ufeff"), "manifest 需带 BOM 供 Excel 直开"
        assert "71-13-00-010-010-A" in manifest and "附件数" in manifest
        failed = (tmp_path / "_failed.log").read_text(encoding="utf-8")
        assert "24-21-51-81B" in failed and "搜索无结果" in failed


class TestManualMetaSingleSource:
    """参考手册校验元数据必须单一来源。

    历史问题：同一份章节号正则曾同时硬编码在 Python、Jinja 宏、JS 三处，
    任一处改动就会导致前端放行而后端拒绝（或反之）。
    现在唯一来源是 services/manual_chapter.py，经 context 传给模板与 JS。
    """

    @staticmethod
    def _read(rel: str) -> str:
        return (ROOT / rel).read_text(encoding="utf-8")

    def test_python_is_the_source(self):
        from reqman.services import manual_chapter as mc

        # 四类都必须有提示与占位（前端切换类型时依赖它们）
        assert set(mc.MANUAL_TYPES) == {"AMM", "IPC", "PNR", "PNR-IPC", "MAT"}
        assert set(mc.TYPE_HINT) == {"AMM", "IPC", "PNR", "PNR-IPC", "MAT"}
        assert set(mc.TYPE_PLACEHOLDER) == {"AMM", "IPC", "PNR", "PNR-IPC", "MAT"}
        # 前端 pattern 机制已移除：空 pattern 属性会被浏览器当成「只允许空串」，
        # 曾导致件号/互换性行永远校验失败、整张表单无法提交。
        assert not hasattr(mc, "HTML_PATTERN")

    def test_template_has_no_hardcoded_regex(self):
        """模板不得再硬编码正则字面量。"""
        html = self._read("src/reqman/templates/macros/tables.html")
        assert r"d{2}-" not in html, "模板内出现硬编码章节号正则，应改用传入的元数据"

    def test_manual_row_renders_no_pattern_attribute(self):
        """回归：件号/互换性行曾渲染 pattern=""，浏览器视为「只允许空串」。

        结果是有这类行的卡片永远无法提交表单（切换类型才恢复，因为 JS 会
        removeAttribute）。此处直接渲染宏，断言输出里没有任何 pattern 属性。
        """
        from jinja2 import Environment, FileSystemLoader

        env = Environment(loader=FileSystemLoader(str(ROOT / "src" / "reqman" / "templates")))
        tpl = env.from_string(
            '{% import "macros/tables.html" as t %}'
            '{{ t.manual_row("PNR", "NAS1149F0332P", "", true, true,'
            ' {"PNR": "件号"}, {"PNR": "例如 NAS1149F0332P"}, {"PNR": "件号"}) }}'
            '{{ t.manual_row("AMM", "71-13-00-010-010-A", "", true, true,'
            ' {"AMM": "AMM"}, {"AMM": "例如 71-13"}, {"AMM": "AMM"}) }}')
        html = tpl.render()
        assert "pattern=" not in html, "输入框不应再有 pattern 属性"
        assert "NAS1149F0332P" in html and "71-13-00-010-010-A" in html

    def test_javascript_has_no_hardcoded_regex(self):
        js = self._read("src/reqman/static/js/reqman.js")
        assert r"d{2}-" not in js, "JS 内出现硬编码章节号正则，应读 __REQMAN_MANUAL_META__"
        assert "__REQMAN_MANUAL_META__" in js, "JS 应读取模板注入的元数据"

    def test_base_template_serializes_python_meta(self):
        """base.html 负责把 Python 的元数据序列化给 JS。"""
        html = self._read("src/reqman/templates/base.html")
        assert "__REQMAN_MANUAL_META__" in html
        assert "manual_placeholder" in html
        assert "pattern:" not in html, "前端元数据不应再有 pattern 字段"


class TestBootstrapResilience:
    """启动阶段必须容错：一次 goto 超时不能作废整批（2026-12 实测缺陷）。

    用户场景：AirNavX 瞬时抖动 30s，_worker 启动时 page.goto 超时，
    异常经 fut.result() 抛到 export_category，导致 40 份任务全部作废，
    连 manifest 都没生成。
    """

    @staticmethod
    def _tool():
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import main as tool

        return tool

    def test_bootstrap_retries_then_raises(self, monkeypatch):
        """重试耗尽后应抛出明确错误，且登录只做一次（不该重复登录）。"""
        tool = self._tool()
        login_calls = {"n": 0}
        goto_calls = {"n": 0}

        def fake_login(*a, **k):
            login_calls["n"] += 1

        class _FakePage:
            """最小 page 桩：只覆盖 _bootstrap 用到的成员。"""

            def goto(self, *a, **k):
                goto_calls["n"] += 1
                raise RuntimeError("模拟超时")

            def wait_for_timeout(self, _ms):
                return None

        monkeypatch.setattr(tool, "auto_login", fake_login)
        with pytest.raises(RuntimeError) as exc:
            tool._bootstrap(_FakePage(), "http://x", "code", ("1", "B-1", "2"), attempts=3)
        assert login_calls["n"] == 1, "登录应只做一次（重试不该重复登录）"
        assert goto_calls["n"] == 3, "进搜索页应重试 3 次"
        assert "启动失败" in str(exc.value)

    def test_worker_marks_tasks_failed_instead_of_raising(self, monkeypatch, tmp_path):
        """线程启动失败时，未完成任务应标记 fail，异常不外抛。"""
        import threading

        tool = self._tool()

        def boom(*a, **k):
            raise RuntimeError("模拟导航超时")

        monkeypatch.setattr(tool, "_bootstrap", boom)
        results: list[dict] = []
        lock = threading.Lock()
        tasks = [
            (tmp_path, {"type": "AMM", "chapter": "71-13-00-010-010-A", "label": "甲"}, 1, 0),
            (tmp_path, {"type": "AMM", "chapter": "71-13-00-410-010-A", "label": "乙"}, 2, 1),
        ]
        # 不抛异常即为通过
        tool._worker(1, tasks, "http://127.0.0.1:1", "x", ("1", "B-1", "2"),
                     False, False, tmp_path, results, lock)
        assert len(results) == 2, "两个未完成任务都应有记录"
        assert all(r["status"] == "fail" for r in results)
        assert all("线程" in r["err"] for r in results)

    def test_export_category_survives_worker_crash(self, monkeypatch, tmp_path):
        """单线程未捕获异常不得终止整批。"""
        tool = self._tool()

        def boom(*a, **k):
            raise RuntimeError("模拟线程崩溃")

        monkeypatch.setattr(tool, "_worker", boom)
        # export_category 会读取 Access code；CI 无 .access_code 文件，
        # 必须显式注入，否则抛 SystemExit 使测试失败（不能依赖本机凭据）。
        monkeypatch.setattr(tool, "get_access_code", lambda: "test-code")
        wl = {"package": "T", "reg": "B-8687", "msn": "07720", "fsn": "561",
              "airnav_base": "http://127.0.0.1:1",
              "groups": [{"name": "G", "kind": "card", "manuals": [
                  {"type": "AMM", "chapter": "71-13-00-010-010-A", "label": "甲"}]}]}
        results, _, _ = tool.export_category(wl, tmp_path, concurrency=2,
                                             airnav_base=wl["airnav_base"])
        assert isinstance(results, list), "应正常返回而非抛异常"

    def test_all_goto_have_explicit_timeout(self):
        """每一处 page.goto 都要显式超时，不能依赖 Playwright 默认 30s。"""
        src = (ROOT / "tools" / "airnav_pdf" / "browser.py").read_text(encoding="utf-8")
        lines = src.splitlines()
        gotos = [i for i, line in enumerate(lines) if ".goto(" in line]
        assert gotos, "未找到 goto 调用"
        assert "NAV_TIMEOUT_MS" in src
        # 每处 goto 自身或其续行必须带 timeout=
        for idx in gotos:
            stmt = lines[idx] + (lines[idx + 1] if idx + 1 < len(lines) else "")
            assert "timeout=" in stmt, f"L{idx + 1} 的 goto 未显式设置超时"



class TestApplicabilityPreserved:
    """导出必须保留飞机适用性（tailNumber），否则 PDF 页脚机号为空。

    2026-12 用户实测缺陷：导出的手册「未选定飞机号」。
    根因是 search_document 导航到**裸** /search/text（丢弃 wc），
    并且自行拼 document URL 时重建的 wc 不含 tailNumber。

    实测对比（同一份 71-13-00-010-010-A）：
      同页点卡片 → PDF TAIL 行 = "B-6322 - 03158 - 003"   ✓
      拼 URL 跳转 → PDF TAIL 行 = "Print"（机号为空）      ✗
    """

    @staticmethod
    def _browser_src() -> str:
        return (ROOT / "tools" / "airnav_pdf" / "browser.py").read_text(encoding="utf-8")

    def test_search_page_url_carries_wc(self):
        """search_page_url 必须能带上 wc（含 tailNumber）。"""
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import browser as mod

        url = mod.search_page_url("http://x/airnavx", "actype:A320;tailNumber:N3158")
        assert "wc=" in url and "tailNumber:N3158" in url
        # 空 wc 时退化为裸搜索页（仅用于首次进入）
        assert "wc=" not in mod.search_page_url("http://x/airnavx")

    def test_search_document_accepts_wc(self):
        """search_document 必须接收 wc 参数，并据此导航。"""
        import inspect
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import browser as mod

        sig = inspect.signature(mod.search_document)
        assert "wc" in sig.parameters, "search_document 缺少 wc 参数"
        src = inspect.getsource(mod.search_document)
        assert "search_page_url(base_url, wc)" in src, "导航时未带上 wc"

    def test_no_self_built_document_url(self):
        """不得再自行拼 document URL（会丢失 tailNumber）。"""
        src = self._browser_src()
        assert "_open_document" not in src, "_open_document 会重建不含 tailNumber 的 wc"
        assert '/document/{' not in src, "仍有自行拼接 document 地址的代码"

    def test_attachment_url_takes_explicit_params(self):
        """附件地址改为显式传参（同页点击后 URL 里没有文档 itemId）。"""
        import inspect
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import browser as mod

        sig = inspect.signature(mod.build_attachment_url)
        for name in ("base_url", "doc_item", "wc", "tr_id"):
            assert name in sig.parameters, f"build_attachment_url 缺少 {name}"

    def test_bootstrap_returns_wc_with_tailnumber(self):
        """_bootstrap 必须返回含 tailNumber 的 wc，否则后续导出丢适用性。"""
        import inspect
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import main as tool

        src = inspect.getsource(tool._bootstrap)
        assert "current_wc" in src
        assert "tailNumber" in src, "未校验 wc 含 tailNumber"
        assert "return wc" in src


class TestAttachmentUrlAndSlimming:
    """附件地址推导 + 本轮精简项回归（2026-12）。"""

    @staticmethod
    def _browser():
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import browser as mod

        return mod

    def test_revision_of_extracts_sgml_prefix(self):
        """revisionItemId 必须是 {数字}_SGML_C，不能把整个 itemId 传过去。

        原实现条件写反（`if "_SGML" not in doc_item`），实际总是走 else
        返回整个 itemId；AirNavX 宽容才没暴露。
        """
        b = self._browser()
        cases = {
            "802491_SGML_C_EN71130001001000": "802491_SGML_C",
            "802491_SGML_C_EN32422700000100": "802491_SGML_C",
            "802248_SGML_C_EN24215181B": "802248_SGML_C",
            "802491_SGML_C": "802491_SGML_C",
        }
        for item, want in cases.items():
            assert b.revision_of(item) == want, f"{item} 推导错误"

    def test_attachment_url_uses_revision_not_full_item(self):
        b = self._browser()
        url = b.build_attachment_url("http://x/airnavx", "802491_SGML_C_EN71130001001000",
                                     "actype:A321;tailNumber:N1", "TR1")
        assert "revisionItemId=802491_SGML_C&" in url
        assert "revisionItemId=802491_SGML_C_EN" not in url

    def test_no_dead_pdf_stem(self):
        """pdf_stem 已无生产调用，应删除（避免与 safe_segment 重复维护）。"""
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import main as tool

        assert not hasattr(tool, "pdf_stem")

    def test_bootstrap_logs_in_once(self):
        """登录必须在重试循环外，只做一次。"""
        import inspect
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import main as tool

        src = inspect.getsource(tool._bootstrap)
        login_pos = src.index("auto_login(page")
        loop_pos = src.index("for attempt in range")
        assert login_pos < loop_pos, "auto_login 必须在重试循环之前"

    def test_attachment_loop_skips_trailing_research(self):
        """最后一个附件下完不必再回文档页（省一次 5-8s 搜索）。"""
        import inspect
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import main as tool

        src = inspect.getsource(tool._export_one)
        assert "att_index < len(attachments) - 1" in src, \
            "缺少「仅在有下一个附件时才重新搜索」的判断"


class TestNoFixedSleepInHotPath:
    """每份手册的热路径上不得有固定 sleep（2026-12 性能回归防线）。

    实测教训：曾用「等标题变化」判断文档就绪，但同页点击后标题始终不变
    （一直是 `Search : ...`），导致每份手册空等满 20s 超时，
    24s/份 → 修正后 2.4s/份。
    """

    @staticmethod
    def _src(rel: str) -> str:
        return (ROOT / rel).read_text(encoding="utf-8")

    def test_search_document_has_no_fixed_sleep(self):
        """search_document 不应有 wait_for_timeout 死等（搜索框约 0.1s 就出现）。"""
        import inspect
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import browser as mod

        body = inspect.getsource(mod.search_document)
        assert "wait_for_timeout(2000)" not in body, "search_document 不应固定等 2s"
        # 点击卡片后不得再靠「标题变化」判断就绪
        assert "document.title" not in body, "标题在搜索页不会变化，不能作为就绪判据"

    def test_select_aircraft_waits_by_locator(self):
        """选机下拉平均 10s 才渲染，必须用定位器轮询，不能靠固定 sleep。"""
        import inspect
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import browser as mod

        body = inspect.getsource(mod.select_aircraft)
        assert 'wait_for(state="visible"' in body, "应使用定位器 wait_for 等待下拉"

    def test_worker_has_no_duplicate_navigation(self):
        """worker 循环尾部不应再 goto 搜索页——search_document 内部已导航。"""
        import inspect
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import main as tool

        body = inspect.getsource(tool._worker)
        assert 'page.goto(search_page_url' not in body or                "回到搜索页" not in body, "worker 尾部不应重复导航"


class TestSearchResilience:
    """搜索阶段化与重试（2026-12 并发偶发失败修复）。

    背景：并发导出时页面会间歇性卡顿，原先等待固定 30s 且失败只做「整页重载」，
    单份最坏 60s 才判失败；且所有失败都报同一句「搜索无结果」，无法定位卡在哪一步。
    """

    @staticmethod
    def _browser():
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import browser as mod

        return mod

    @staticmethod
    def _tool():
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import main as mod

        return mod

    def test_stage_error_carries_stage(self):
        b = self._browser()
        err = b.SearchStageError("搜索无结果", "TASK 1-2-3")
        assert err.stage == "搜索无结果"
        assert "搜索无结果" in str(err)
        assert isinstance(err, RuntimeError), "应可用 except Exception 兜住"

    def test_search_timeout_default_is_15s(self):
        import inspect

        b = self._browser()
        sig = inspect.signature(b.search_document)
        assert sig.parameters["timeout_ms"].default == 15000
        assert sig.parameters["reload"].default is True

    def test_login_lost_raises_runtime_error_not_systemexit(self):
        """登录态丢失必须是普通异常。

        原先抛 SystemExit，而它不是 Exception 子类，会绕过 _export_one /
        _worker / export_category / main 的全部兜底，导致该线程剩余任务
        从 manifest 里静默消失。
        """
        b = self._browser()

        class FakePage:
            def evaluate(self, js):
                return {"modal": True, "task": False, "btn": False}

            def wait_for_timeout(self, ms):
                pass

        with pytest.raises(RuntimeError) as exc:
            b.wait_task_ready(FakePage(), 1000)
        assert not isinstance(exc.value, SystemExit)

    def test_box_missing_reports_stage(self):
        b = self._browser()

        class Box:
            def wait_for(self, **kwargs):
                raise RuntimeError("timeout")

        class Role:
            @property
            def first(self):
                return Box()

        class FakePage:
            def goto(self, *a, **k):
                pass

            def get_by_role(self, *a, **k):
                return Role()

        with pytest.raises(b.SearchStageError) as exc:
            b.search_document(FakePage(), "http://x", "kw", "AMM", "ch-1")
        assert exc.value.stage == "搜索框未出现"

    def test_no_result_reports_stage(self):
        b = self._browser()

        class Box:
            def wait_for(self, **kwargs):
                pass

            def click(self):
                pass

            def fill(self, value):
                pass

        class Button:
            @property
            def first(self):
                return self

            def click(self):
                pass

        class Role:
            def __init__(self, kind):
                self.kind = kind

            @property
            def first(self):
                return Box() if self.kind == "textbox" else Button()

        class Cards:
            @property
            def first(self):
                return self

            def wait_for(self, **kwargs):
                raise RuntimeError("timeout")

        class FakePage:
            def goto(self, *a, **k):
                pass

            def get_by_role(self, role, **kwargs):
                return Role(role)

            def locator(self, selector):
                return Cards()

        with pytest.raises(b.SearchStageError) as exc:
            b.search_document(FakePage(), "http://x", "kw", "AMM", "ch-1")
        assert exc.value.stage == "搜索无结果"

    def test_reload_false_does_not_navigate(self):
        """原地重搜不应重新 goto（省掉整页重载与 SPA 重新引导）。"""
        b = self._browser()
        nav = []

        class Box:
            def wait_for(self, **kwargs):
                raise RuntimeError("timeout")

        class Role:
            @property
            def first(self):
                return Box()

        class FakePage:
            def goto(self, *a, **k):
                nav.append(a)

            def get_by_role(self, *a, **k):
                return Role()

        with pytest.raises(b.SearchStageError):
            b.search_document(FakePage(), "http://x", "kw", "AMM", "ch-1", reload=False)
        assert nav == [], "reload=False 时不应导航"

    def test_inplace_retry_stages(self):
        tool = self._tool()
        assert tool._SEARCH_RETRY_INPLACE == {"搜索无结果", "搜索框未出现"}


    def test_default_concurrency_is_two(self):
        import inspect

        tool = self._tool()
        default = inspect.signature(tool.export_category).parameters["concurrency"].default
        assert default == 2, f"默认并发应为 2，实际 {default}"


    def test_main_catches_base_exception_and_writes_manifest(self):
        """任何异常（含 SystemExit）都要留下 manifest 供排查。"""
        src = (ROOT / "tools" / "airnav_pdf" / "main.py").read_text(encoding="utf-8")
        assert "except BaseException as exc" in src
        assert "_write_reports(out_dir, [])" in src


class TestPwEngineAndPipcSelection:
    """PW 发动机 IPC 在 AirNavX 为 PIPC：发动机识别与结果卡选择。"""

    def test_is_pw_engine(self):
        from reqman.services.manual_chapter import is_pw_engine

        for value in ("PW1100", "pw1100", " PW1100 ", "PW1100G-JM", "pw1100g-jm", "PW1127G-JM"):
            assert is_pw_engine(value), value
        for value in ("V2500-A5", "CFM56-5B", "IAE", "", None):
            assert not is_pw_engine(value), value

    def test_ipc_primary_keyword_unchanged(self):
        from reqman.services.manual_chapter import search_keyword

        assert search_keyword("FIG. 72-61-01-02", "IPC") == "FIG. 72-61-01-02"

    def test_ipc_card_kind(self):
        from reqman.services.manual_chapter import ipc_card_kind

        assert ipc_card_kind("PIPC FIG. 72-61-01-02 - Main Gearbox") == "PIPC"
        assert ipc_card_kind("IPC-IF FIG. 24-21-51-50 - PW ENGINE") == "IPC_IF"
        assert ipc_card_kind("IPC-MF FIG. 24-21-51-51 - IDG") == "IPC_MF"
        assert ipc_card_kind("AMM 72-61-01-960-801-A - Seal") == "AMM"

    def test_pw_prefers_pipc_card_over_generic_ipc(self):
        from reqman.services.manual_chapter import choose_ipc_card_index

        cards = [
            "PIPC FIG. 79-22-01-01 - Magnetic Chip Collectors ** ON ENG TYPE PW1122G-JM PW1127G-JM",
            "PIPC FIG. 79-22-01-01 - Magnetic Chip Collectors ** ON ENG TYPE PW1122G-JM PW1127G-JM",
            "AMM 79-22-01-400-801-A - Installation",
        ]
        assert choose_ipc_card_index(cards, "79-22-01-01", "PW1100") == 0

    def test_non_pw_prefers_generic_ipc_mf(self):
        from reqman.services.manual_chapter import choose_ipc_card_index

        cards = [
            "PIPC FIG. 79-22-01-01 - Magnetic Chip Collectors ** PW",
            "IPC-MF FIG. 79-22-01-01 - Magnetic Chip Collectors",
            "AMM 79-22-01-400-801-A - Installation",
        ]
        assert choose_ipc_card_index(cards, "79-22-01-01", "V2500-A5") == 1

    def test_pw_idg_chapter_only_generic_ipc_mf_still_matches(self):
        from reqman.services.manual_chapter import choose_ipc_card_index

        cards = [
            "IPC-MF FIG. 24-21-51-51 - IDG-INTEGRATED DRIVE GENERATOR",
            "IPC-IF FIG. 24-21-51-50 - IDG INSTL-PW ENGINE Zone(s) 430,440",
            "AMM 24-21-51-400-804-A - Installation",
        ]
        # 章节 24-21-51-51 只命中首条 IPC-MF；IPC-IF 是相邻 50 图，不能按章节误选
        assert choose_ipc_card_index(cards, "24-21-51-51", "PW1100") == 0


class TestMaterialNumberManual:
    """材料号（MAT）：手工类型/录入，不做 CP 自动识别；未登录 AMRO 时只提示不启动浏览器。"""

    def test_mat_type_manual_only(self):
        from reqman.services.manual_chapter import (
            MANUAL_TYPES,
            TYPE_LABEL,
            TYPE_MAT,
            TYPE_PLACEHOLDER,
            detect_type,
            normalize_chapter,
            validate_chapter,
        )
        assert TYPE_MAT == "MAT"
        assert "MAT" in MANUAL_TYPES and TYPE_LABEL["MAT"] == "材料号"
        assert TYPE_PLACEHOLDER["MAT"]
        assert normalize_chapter(" cp1039 ", TYPE_MAT) == "CP1039"
        ok, msg = validate_chapter("CP1039", TYPE_MAT)
        assert ok, msg
        # 明确不做自动识别：CP 号只能由用户手工选择材料号类型
        assert detect_type("CP1039") == ""

    def test_export_material_requires_amro_login(self, tmp_path):
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "airnav_pdf"))
        from amro_material import NOT_LOGGED_ERR, export_material_entries

        group_dir = tmp_path / "孔探卡"
        entries = [(group_dir, {"type": "MAT", "chapter": "CP1039", "label": "acetone"}, 1, 7)]
        results = export_material_entries({"amro_logged_in": False}, entries)
        assert len(results) == 1
        r = results[0]
        assert r["status"] == "fail" and r["chapter"] == "CP1039" and r["_seq"] == 7
        assert NOT_LOGGED_ERR in r["err"] and "AMRO 未登录" in r["err"]


class TestToolkitPackagingAndVersion:
    """配置工具包必须包含本机运行时模块，并按日期版本上报/提示更新。"""

    def test_zip_contains_all_runtime_modules_and_version(self):
        import io
        import zipfile

        from reqman.config import TOOLKIT_VERSION
        from reqman.services.toolkit_package import build_toolkit

        root = Path(__file__).resolve().parents[1]
        zf = zipfile.ZipFile(io.BytesIO(build_toolkit("http://toolkit-test")))
        names = set(zf.namelist())

        for module in (root / "tools" / "airnav_pdf").glob("*.py"):
            if module.name != "__init__.py":
                assert module.name in names, f"{module.name} 未打进配置工具包"
        assert "manual_chapter.py" in names
        assert "toolkit_version.txt" in names
        assert zf.read("toolkit_version.txt").decode("utf-8").strip() == TOOLKIT_VERSION
        assert b"export_material_entries" in zf.read("amro_material.py")

    def test_toolkit_date_version_status(self):
        from reqman.services import toolkit_status

        latest = "2026.12.21"
        unknown = toolkit_status.record_report("192.0.2.10", "", latest)
        assert unknown["update_available"] is True
        assert ("未检测到" in unknown["message"] or "重新下载" in unknown["message"])

        old = toolkit_status.record_report("192.0.2.11", "2026.12.20", latest)
        assert old["update_available"] is True

        current = toolkit_status.record_report("192.0.2.12", latest, latest)
        assert current["update_available"] is False

        dev = toolkit_status.record_report("192.0.2.13", "dev", latest)
        assert dev["update_available"] is False

        no_report = toolkit_status.get_status("192.0.2.99", latest)
        assert no_report["reported"] is False
        assert no_report["update_available"] is False


class TestCookieShapeAndToolkitAlerts:
    def test_server_cookie_dict_to_playwright_list(self):
        from reqman.services.connectors.session import cookies_to_playwright_list

        cookies = cookies_to_playwright_list({
            "JSESSIONID": "session-value",
            "_amro_sk": "sk-value",
            "_udid": "udid-value",
            "i18next": "zh",
        })
        assert len(cookies) == 4
        assert {c["name"] for c in cookies} == {"JSESSIONID", "_amro_sk", "_udid", "i18next"}
        assert all(c["domain"] == ".sichuanair.com" for c in cookies)
        assert all(c["path"] == "/" and c["sameSite"] == "Lax" for c in cookies)
        assert all("value" in c and c["value"] for c in cookies)

    def test_local_normalize_accepts_dict_and_list(self):
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "airnav_pdf"))
        from amro_material import _normalize_cookies

        as_dict = _normalize_cookies({"JSESSIONID": "a", "_amro_sk": "b"})
        assert len(as_dict) == 2
        assert as_dict[0]["domain"] == ".sichuanair.com"
        as_list = _normalize_cookies([{"name": "x", "value": "y"}])
        assert as_list[0]["name"] == "x"
        assert _normalize_cookies({}) == []

    def test_no_automatic_protocol_failure_alerts(self):
        root = Path(__file__).resolve().parents[1]
        form = (root / "src/reqman/templates/generate/form.html").read_text(encoding="utf-8")
        js = (root / "src/reqman/static/js/reqman.js").read_text(encoding="utf-8")
        assert "manualToolkitHint" not in form
        assert "showToolkitAlert" not in js
        assert "未能唤起本地工具" not in js
        assert "renderToolkitStatus" in js


    def test_amro_entry_url_normalizes_login_shell(self):
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "airnav_pdf"))
        from amro_material import AMRO_WEB_HOME_URL, amro_entry_url

        assert amro_entry_url("") == AMRO_WEB_HOME_URL
        assert amro_entry_url("https://me.sichuanair.com") == AMRO_WEB_HOME_URL
        assert amro_entry_url("https://me.sichuanair.com/") == AMRO_WEB_HOME_URL
        assert amro_entry_url("https://me.sichuanair.com/login.shtml") == AMRO_WEB_HOME_URL
        assert amro_entry_url("https://me.sichuanair.com/views/home.shtml") == AMRO_WEB_HOME_URL
        deep = "https://me.sichuanair.com/views/part-number?plugin=MM_PARTNUMBERCHAXUN_LIST"
        assert amro_entry_url(deep) == deep


class TestDuplicateManualNaming:
    def test_duplicate_stem_keys_and_unique_pdf_suffix(self, tmp_path):
        import main as tool

        tool._reset_pdf_name_reservations()
        group = tmp_path / "CSCA320"
        group.mkdir()
        e1 = {"type":"AMM", "chapter":"28-22-00-710-001", "label":"同名手册"}
        e2 = {"type":"AMM", "chapter":"28-22-00-710-002", "label":"同名手册"}
        tasks = [(group, e1, 1, 0), (group, e2, 2, 1)]

        dup_keys, counts = tool._duplicate_stem_keys(tasks)
        stem = tool._task_stem(e1, 1)
        assert stem == "同名手册"
        assert counts[(group, stem)] == 2
        assert (group, stem) in dup_keys

        first = tool._unique_pdf(group, stem)
        first.write_bytes(b"pdf")
        tool._reset_pdf_name_reservations()
        second = tool._unique_pdf(group, stem)
        assert first.name == "同名手册.pdf"
        assert second.name == "同名手册_2.pdf"

    def test_amro_material_uses_exact_combogrid_entry(self):
        root = Path(__file__).resolve().parents[1]
        src = (root / "tools" / "airnav_pdf" / "amro_material.py").read_text(encoding="utf-8")
        assert "mm_partnumber_list.shtml" in src
        assert "I_MATER_NO_FLEET" in src
        assert "#seach" in src
        assert "input[type='text']:visible" not in src


    def test_material_base_code_strips_a320_suffix(self):
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "airnav_pdf"))
        from amro_material import material_base_code

        assert material_base_code("03ABA1") == "03ABA1"
        assert material_base_code(" 03ABA1 ") == "03ABA1"
        assert material_base_code("03ABA1(A320)") == "03ABA1"
        assert material_base_code("03ABA1（A320）") == "03ABA1"
        assert material_base_code("") == ""

    def test_login_page_detects_password_frame(self):
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "airnav_pdf"))
        from amro_material import _is_login_page

        class FakeLocator:
            def __init__(self, visible):
                self.visible = visible

            @property
            def first(self):
                return self

            def is_visible(self, timeout=0):
                return self.visible

        class FakeFrame:
            def __init__(self, url, password_visible):
                self.url = url
                self.password_visible = password_visible

            def locator(self, selector):
                return FakeLocator(self.password_visible)

        class FakePage:
            url = "https://me.sichuanair.com/views/home.shtml"

            def __init__(self):
                self.frames = [
                    FakeFrame("https://me.sichuanair.com/views/home.shtml", False),
                    FakeFrame("https://me.sichuanair.com/login-frame", True),
                ]

        assert _is_login_page(FakePage()) is True

        class LoggedInPage(FakePage):
            def __init__(self):
                self.frames = [FakeFrame("https://me.sichuanair.com/views/home.shtml", False)]

        assert _is_login_page(LoggedInPage()) is False

    def test_material_menu_timeout_and_diagnostics_contract(self):
        root = Path(__file__).resolve().parents[1]
        src = (root / "tools" / "airnav_pdf" / "amro_material.py").read_text(encoding="utf-8")
        assert "MENU_CLICK_TIMEOUT_MS = 8000" in src
        assert "INVENTORY_READY_TIMEOUT_S = 15" in src
        assert "_frame_diagnostics" in src


    def test_amro_easyui_query_flow_strings(self):
        root = Path(__file__).resolve().parents[1]
        src = (root / "tools" / "airnav_pdf" / "amro_material.py").read_text(encoding="utf-8")
        assert "keyHandler.query" in src
        assert "selectRow" in src
        assert "I_MATER_NO_FLEET" in src
        assert "a#seach.searchBtn" in src

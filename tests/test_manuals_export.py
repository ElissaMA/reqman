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
class TestCleanUrl:
    def test_strips_tail_number_from_wc(self):
        from urlclean import clean_url

        cleaned = clean_url(f"{AIRNAV}?itemId=X&itemType=DATAMODULE&{WC_DIRTY}")
        assert "tailNumber" not in cleaned
        # 业务关键参数必须保留
        for token in ("actype:A318", "actype:A321", "customization:CSC", "doctype:AMM", "itemId=X"):
            assert token in cleaned

    def test_strips_fsn_appended_by_airnav(self):
        from urlclean import clean_url

        cleaned = clean_url(f"{AIRNAV}?itemId=X&{WC_DIRTY};FSN:456")
        assert "FSN" not in cleaned
        assert "doctype:AMM" in cleaned

    def test_strips_standalone_query_params(self):
        from urlclean import clean_url

        cleaned = clean_url(f"{AIRNAV}?itemId=X&tailNumber=N999&msn=06369&wc=doctype:AMM;tail_number:N1")
        for token in ("tailNumber", "msn=", "tail_number"):
            assert token not in cleaned
        assert "wc=doctype:AMM" in cleaned

    def test_is_airnav_url(self):
        from urlclean import is_airnav_url

        assert is_airnav_url(AIRNAV)
        assert not is_airnav_url("http://evil.example.com/x")
        assert not is_airnav_url("ftp://tp3.sichuanair.com/airnavx/x")


# ---------- 专业聚合 ----------
class TestManualsAggregation:
    @staticmethod
    def _store(tmp_path):
        from reqman.models.json_store import JsonStore

        return JsonStore(str(tmp_path / "m.json"))

    def _seed(self, store):
        store.add("E-1", "卡1", "发动机")
        store.add("E-2", "卡2", "发动机")
        store.add("B-1", "卡3", "机体")
        st = store.add_set("发动机组", "d", "发动机")
        store.update_set(st["id"], manuals=[{"type": "AMM", "chapter": "71-13-00-010-010-A", "label": ""}])
        for code in ("E-1", "E-2"):
            card = store.find_by_code(code)
            store.update(card["id"], set_id=st["id"])
        return st

    def test_groups_by_set_and_card(self, tmp_path):
        from reqman.services.manuals_service import collect_manuals

        store = self._store(tmp_path)
        st = self._seed(store)
        pkg = {"matched": [
            {"task_code": "E-1", "category": "发动机", "set_id": st["id"],
             "manuals": [{"type": "AMM", "chapter": "71-13-00-410-010-A", "label": ""}]},
            {"task_code": "E-2", "category": "发动机", "set_id": st["id"], "manuals": []},
        ]}
        groups = collect_manuals(store, pkg, "发动机")
        assert len(groups) == 1
        assert groups[0]["kind"] == "set" and groups[0]["name"] == "发动机组"
        # 组手册 + 成员卡手册合并去重
        assert {m["chapter"] for m in groups[0]["manuals"]} == {"71-13-00-010-010-A", "71-13-00-410-010-A"}

    def test_standalone_card_is_own_group(self, tmp_path):
        from reqman.services.manuals_service import collect_manuals

        store = self._store(tmp_path)
        store.add("B-1", "卡3", "机体")
        pkg = {"matched": [{"task_code": "B-1", "category": "机体",
                            "manuals": [{"type": "AMM", "chapter": "78-32-00-010-010-A", "label": ""}]}]}
        groups = collect_manuals(store, pkg, "机体")
        assert len(groups) == 1
        assert groups[0]["kind"] == "card"
        assert [m["chapter"] for m in groups[0]["manuals"]] == ["78-32-00-010-010-A"]

    def test_empty_category(self, tmp_path):
        from reqman.services.manuals_service import collect_manuals, summary

        store = self._store(tmp_path)
        assert collect_manuals(store, {"matched": []}, "电子") == []
        assert summary(store, {"matched": []}).get("电子") == 0


# ---------- 协议解析 ----------
class TestProtocolUrl:
    def test_parses_server_package_category(self):
        from main import parse_protocol_url

        parsed = parse_protocol_url(
            "ReqManManuals://8.137.15.167/?package=abc-123&category=%E5%8F%91%E5%8A%A8%E6%9C%BA")
        assert parsed == {"server": "http://8.137.15.167", "package": "abc-123", "category": "发动机"}

    def test_missing_input(self):
        from main import parse_protocol_url

        assert parse_protocol_url("") == {}


# ---------- 配置包 ----------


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

    def test_prefix_derived_from_base(self):
        from reqman import config

        assert config.AIRNAV_URL_PREFIX == config.AIRNAV_BASE_URL + "/"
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
        """全部缺失时应列出可创建路径，而不是越界崩溃。"""
        tool = self._tool()
        monkeypatch.delenv("AIRNAV_ACCESS_CODE", raising=False)
        monkeypatch.setattr(tool, "TOOL_DIR", tmp_path / "empty")
        with pytest.raises(SystemExit) as exc:
            tool.get_access_code()
        msg = str(exc.value)
        assert "未找到 AirNavX Access code" in msg
        assert ".access_code" in msg
        assert "AIRNAV_ACCESS_CODE" in msg


class TestManualPageCompatibility:
    """不同手册页类型的就绪判据与打印流程（2026-11 实测校准）。

    302S 机体 3 份手册：SHEET（插图页）、AMM（任务页）、IPC（部件页）。
    此前三类都会「页面未就绪」或「PRINT_HTML_EMPTY」。
    """

    @staticmethod
    def _ready_js():
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import browser as mod

        return mod.READY_JS, mod.CLICK_PRINT_JS, mod.CLICK_DISCLAIMER_JS

    def test_ready_js_accepts_figure_pages(self):
        """就绪判据不能只认 `TASK xx-xx`：插图页编号形如 Figure 21-52-23-…"""
        ready, _, _ = self._ready_js()
        assert "Figure" in ready, "插图页（SHEET/IPC）会被误判未就绪"
        assert "hasBody" in ready, "缺少正文长度下限，登录页可能误判就绪"

    def test_print_button_excludes_ng_hide(self):
        """Print 按钮常驻 DOM，不可用时带 ng-hide：必须排除否则点击无效。"""
        _, click, _ = self._ready_js()
        assert "ng-hide" in click
        assert "offsetParent" in click, "仅靠 display/visibility 无法排除被 Angular 隐藏的按钮"

    def test_disclaimer_click_returns_outside_loop(self):
        """免责声明按钮查找的 return 必须在循环外。

        原实现把 `return false` 写在 for 内，第一个不匹配的按钮就会中断查找，
        导致只含一个 PRINT 按钮的对话框也可能点不到。
        """
        _, _, disclaimer = self._ready_js()
        body = disclaimer.split("=>", 1)[1]
        loop_start = body.index("for (")
        # 循环体必须整体闭合后才允许 return false
        assert body.rindex("return false") > body.index("}") , "return false 疑似仍在循环内"
        assert "return true" in body and loop_start < body.index("return true")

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
        assert not hasattr(tool, "pdf_name_from_url"), "已由 pdf_stem（用备注命名）替代"


class TestInlineResources:
    """打印捕获必须内联全部外部资源，否则 PDF 里图片全丢（2026-11 实测）。"""

    @staticmethod
    def _mod():
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import browser as mod

        return mod

    def test_inline_js_handles_all_resource_kinds(self):
        """内联需覆盖 img/CSS/@import/字体/srcset/script，缺一即内容不全。"""
        js = self._mod().INLINE_JS
        for token in ("img, source, input[type=\"image\"]", "link[rel~=\"stylesheet\" i]",
                      "@import", "url(", "srcset", "script[src]"):
            assert token in js, f"INLINE_JS 未处理 {token}"

    def test_inline_js_embeds_as_data_uri(self):
        js = self._mod().INLINE_JS
        assert "data:" in js and "base64" in js
        assert "sniffMime" in js, "需按字节头嗅探 MIME，否则图片类型错"

    def test_print_capture_calls_inline(self):
        import inspect

        src = inspect.getsource(self._mod().print_capture)
        assert "inline_resources" in src, "捕获后未执行内联"
        assert "base_url" in src, "内联需 base_url 解析相对路径"

    def test_inline_failure_does_not_break_export(self):
        """内联异常时退回原始 HTML，保证仍能出 PDF（内容可能缺图但不失败）。"""
        import inspect

        src = inspect.getsource(self._mod().inline_resources)
        assert "except Exception" in src
        assert "return raw_html" in src


class TestOutputNaming:
    """文件夹用中文标题、PDF 用参考手册备注。"""

    @staticmethod
    def _mod():
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import main as tool

        return tool

    def test_pdf_stem_prefers_label(self):
        tool = self._mod()
        assert tool.pdf_stem("旁通管拆", "http://x/toc?itemId=EN123456", 1) == "旁通管拆"

    def test_pdf_stem_falls_back_to_chapter(self):
        tool = self._mod()
        url = "http://x/toc?itemId=CSC_EN21522300000200"
        got = tool.pdf_stem("", url, 1)
        assert got == "manual_01" or "-" in got, f"兜底命名异常：{got}"

    def test_pdf_stem_sanitizes_illegal_chars(self):
        tool = self._mod()
        assert "/" not in tool.pdf_stem("旁通/管:拆", "http://x", 1)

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


class TestPrintRetryStrategy:
    """打印重试策略：首次失败必须 reload（坏页面上重试无效）。"""

    @staticmethod
    def _src():
        import inspect
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import browser as mod

        return inspect.getsource(mod.print_capture)

    def test_reloads_after_failure(self):
        src = self._src()
        assert "page.reload()" in src, "失败后必须 reload，否则在坏页面上空转"
        assert "full_msn" in src, "reload 后需重新选机以保持适用性"

    def test_first_attempt_short_window(self):
        """首次等待窗口要短，避免白等 20s。"""
        src = self._src()
        assert "4 if attempt == 0" in src, "首次应快速失败并 reload"

    def test_retries_search_on_transient_failure(self):
        """批量导出需对导航竞争等瞬时失败重试。"""
        import inspect
        import sys

        sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))
        import main as tool

        src = inspect.getsource(tool._export_one)
        assert "for attempt in range(2)" in src, "搜索打开缺少重试"
        assert "search_document" in src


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

    def test_validate_rejects_wrong_format(self):
        m = self._mod()
        ok, _ = m.validate_chapter("71-13-00-010-010-A", "AMM")
        assert ok
        ok, msg = m.validate_chapter("24-21-51-81B", "AMM")
        assert not ok and "AMM" in msg
        ok, _ = m.validate_chapter("24-21-51-81B", "IPC")
        assert ok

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

"""参考手册导出：URL 清洗、专业聚合、协议解析、配置包（不访问网络）。"""
import io
import sys
import zipfile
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
        store.update_set(st["id"], manuals=[{"url": "http://x/airnavx/a", "label": ""}])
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
             "manuals": [{"url": "http://x/airnavx/b", "label": ""}]},
            {"task_code": "E-2", "category": "发动机", "set_id": st["id"], "manuals": []},
        ]}
        groups = collect_manuals(store, pkg, "发动机")
        assert len(groups) == 1
        assert groups[0]["kind"] == "set" and groups[0]["name"] == "发动机组"
        # 组手册 + 成员卡手册合并去重
        assert set(groups[0]["urls"]) == {"http://x/airnavx/a", "http://x/airnavx/b"}

    def test_standalone_card_is_own_group(self, tmp_path):
        from reqman.services.manuals_service import collect_manuals

        store = self._store(tmp_path)
        store.add("B-1", "卡3", "机体")
        pkg = {"matched": [{"task_code": "B-1", "category": "机体",
                            "manuals": [{"url": "http://x/airnavx/c", "label": ""}]}]}
        groups = collect_manuals(store, pkg, "机体")
        assert groups == [{"name": "B-1", "kind": "card", "urls": ["http://x/airnavx/c"]}]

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
class TestManualsPackage:
    def test_package_contains_scripts_and_no_secret(self):
        from reqman.services.manuals_package import build_package

        data = build_package("http://8.137.15.167")
        zf = zipfile.ZipFile(io.BytesIO(data))
        names = set(zf.namelist())
        assert {"main.py", "browser.py", "urlclean.py",
                "start_manuals.bat", "register_protocol.bat", "README.txt"} <= names
        protocol = zf.read("register_protocol.bat").decode("utf-8")
        # 独立协议名，避免覆盖 AMRO 的 ReqManLogin
        assert "ReqManManuals" in protocol
        assert "ReqManLogin" not in protocol
        # 凭据绝不进配置包
        for name in names:
            content = zf.read(name).decode("utf-8", errors="ignore")
            assert "airbus123" not in content, f"{name} 含明文凭据"

    def test_bat_uses_delayed_expansion(self):
        from reqman.services.manuals_package import build_package

        zf = zipfile.ZipFile(io.BytesIO(build_package("http://x")))
        start = zf.read("start_manuals.bat").decode("utf-8")
        assert "enabledelayedexpansion" in start
        assert "--protocol-url" in start


# ---------- 凭据查找不阻塞 ----------
class TestAccessCodeLookup:
    def test_reads_project_file_without_prompt(self, monkeypatch, tmp_path):
        import main as tool

        secret = tmp_path / ".access_code"
        secret.write_text("dummy-code", encoding="utf-8")
        monkeypatch.setattr(tool, "ACCESS_CODE_FILE", secret)
        monkeypatch.delenv("AIRNAV_ACCESS_CODE", raising=False)
        assert tool.get_access_code() == "dummy-code"

    def test_env_var_takes_precedence(self, monkeypatch, tmp_path):
        import main as tool

        monkeypatch.setattr(tool, "ACCESS_CODE_FILE", tmp_path / "missing")
        monkeypatch.setenv("AIRNAV_ACCESS_CODE", "from-env")
        assert tool.get_access_code() == "from-env"

    def test_missing_code_raises_instead_of_hanging(self, monkeypatch, tmp_path):
        import main as tool

        monkeypatch.setattr(tool, "ACCESS_CODE_FILE", tmp_path / "a")
        monkeypatch.setattr(tool, "REPO", tmp_path)
        monkeypatch.delenv("AIRNAV_ACCESS_CODE", raising=False)
        with pytest.raises(SystemExit, match="未找到 AirNavX Access code"):
            tool.get_access_code()


# ---------- 代码审查修复回归 ----------
class TestReviewFixes:
    """2026-11 代码审查发现项的定点回归。"""

    def test_protocol_category_used_for_output_stem(self, monkeypatch, tmp_path):
        """C1：协议模式只传 --protocol-url，产物目录名必须含专业（曾用 args.category 得空串）。"""
        import main as tool

        worklist = {"package": "45A", "reg": "B-1822", "msn": "05937", "fsn": "027",
                    "groups": [{"name": "G", "urls": []}]}
        seen = {}

        def fake_fetch(server, package_id, category):
            seen["category"] = category
            return worklist

        monkeypatch.setattr(tool, "fetch_worklist", fake_fetch)
        monkeypatch.setattr(tool, "export_category", lambda *a, **k: (0, 0, []))
        monkeypatch.setattr(tool, "DEFAULT_OUTPUT_ROOT", tmp_path)
        monkeypatch.setattr("sys.argv", [
            "main.py", "--protocol-url",
            "ReqManManuals://x/?package=p1&category=%E5%8F%91%E5%8A%A8%E6%9C%BA",
            "--out", str(tmp_path)])
        tool.main()

        assert seen["category"] == "发动机", "协议里的专业未被传给 fetch_worklist"
        made = [p.name for p in tmp_path.iterdir() if p.is_dir()]
        assert made, "未创建输出目录"
        assert "发动机" in made[0], f"目录名丢失专业：{made[0]}"

    def test_unique_dir_avoids_overwrite(self, tmp_path):
        """M13：同日重复导出不得覆盖既有目录。"""
        import main as tool

        first = tmp_path / "定检参考手册（B-1 45A 发动机）2026-11-17"
        first.mkdir()
        second = tool._unique_dir(first)
        assert second != first and not second.exists()


class TestPackageFixes:
    """C2/H3/H4：配置包自带运行时、依赖声明、README 真实注入地址。"""

    @staticmethod
    def _zip():
        import io
        import zipfile

        from reqman.services.manuals_package import build_package

        return zipfile.ZipFile(io.BytesIO(build_package("http://8.137.15.167")))

    def test_start_bat_uses_bundled_runtime(self):
        """C2：不得硬调系统 python（目标机可能没有），须用 .runtime 自带环境。"""
        bat = self._zip().read("start_manuals.bat").decode("utf-8")
        assert ".runtime\\venv\\Scripts\\python.exe" in bat
        assert "pip install" in bat          # 首次运行自动装依赖
        assert ":nopython" in bat            # 无 Python 时给出明确提示
        assert bat.strip().splitlines()[0].startswith("@echo off")

    def test_zip_ships_requirements(self):
        """H4：依赖必须声明，否则用户无法自建环境。"""
        req = self._zip().read("requirements.txt").decode("utf-8")
        assert "httpx" in req and "playwright" in req

    def test_readme_contains_server_and_no_placeholder(self):
        """H3：README 真实注入服务器地址，且不留未替换占位符。"""
        readme = self._zip().read("README.txt").decode("utf-8")
        assert "http://8.137.15.167" in readme
        assert "%(" not in readme and "{server}" not in readme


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
                            "manuals": [{"url": "http://x/airnavx/a", "label": ""}]}]}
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

        def fake_export(worklist, out_dir, headed=False, airnav_base=""):
            seen["base"] = airnav_base
            return 0, 0, []

        monkeypatch.setattr(tool, "fetch_worklist", lambda *a: {
            "package": "p", "reg": "B-1", "msn": "1", "fsn": "2",
            "airnav_base": "http://server.example.com/airnavx",
            "groups": [{"name": "G", "urls": []}]})
        monkeypatch.setattr(tool, "export_category", fake_export)
        monkeypatch.setattr("sys.argv", [
            "main.py", "--server", "http://127.0.0.1:1", "--package", "p",
            "--category", "发动机", "--out", str(tmp_path),
            "--airnav-base", "http://cli.example.com/airnavx"])
        tool.main()
        assert seen.get("base") == "http://server.example.com/airnavx", \
            f"应优先服务器下发值，实际 {seen}"

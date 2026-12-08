"""件号（PNR）类型：宽松校验 + 搜索取首个 IPC-MF/IF。"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))


class TestPnrValidation:
    """件号只做基础校验：非空、长度、无控制字符；不校验格式。"""

    @staticmethod
    def _mc():
        from reqman.services import manual_chapter as mc

        return mc

    def test_common_part_numbers_accepted(self):
        mc = self._mc()
        # 覆盖实测到的件号形态：纯字母数字、含连字符、长件号
        for pn in ("NAS1149F0332P", "MS21042-3", "AN960-10L",
                   "856A2664G01-FZC", "D0000000000000"):
            ok, msg = mc.validate_chapter(pn, mc.TYPE_PNR)
            assert ok, f"{pn} 应通过校验，实际：{msg}"

    def test_too_short_rejected(self):
        mc = self._mc()
        ok, msg = mc.validate_chapter("AB", mc.TYPE_PNR)
        assert not ok and "过短" in msg

    def test_too_long_rejected(self):
        mc = self._mc()
        ok, msg = mc.validate_chapter("X" * 51, mc.TYPE_PNR)
        assert not ok and "过长" in msg

    def test_empty_rejected(self):
        mc = self._mc()
        ok, msg = mc.validate_chapter("", mc.TYPE_PNR)
        assert not ok and "件号" in msg

    def test_control_char_rejected(self):
        mc = self._mc()
        ok, _ = mc.validate_chapter("NAS\t1149", mc.TYPE_PNR)
        assert not ok

    def test_normalize_keeps_case_and_hyphen(self):
        """件号不做大写化/去空白——连字符与大小写有语义，搜索亦大小写无关。"""
        mc = self._mc()
        assert mc.normalize_chapter("  NAS1149F0332P  ", mc.TYPE_PNR) == "NAS1149F0332P"
        assert mc.normalize_chapter("ms21042-3", mc.TYPE_PNR) == "ms21042-3"

    def test_chapter_normalize_unchanged(self):
        """AMM/IPC 归一化行为不受 PNR 影响。"""
        mc = self._mc()
        assert mc.normalize_chapter("TASK 71-13-00-010-010-A", mc.TYPE_AMM) == "71-13-00-010-010-A"
        assert mc.normalize_chapter("FIG . 72-31-12-80", mc.TYPE_IPC) == "72-31-12-80"

    def test_search_keyword_has_no_prefix(self):
        mc = self._mc()
        assert mc.search_keyword("NAS1149F0332P", mc.TYPE_PNR) == "NAS1149F0332P"

    def test_result_matches_rejects_pnr_page(self):
        """PNR 页不算命中，必须 IPC-MF / IPC-IF。"""
        mc = self._mc()
        assert not mc.result_matches("PNR - IPC NAS1149F0332P (80205) - WASHER", "NAS1", mc.TYPE_PNR)
        assert mc.result_matches("IPC-MF FIG. 32-21-11-14 - DRESSING", "NAS1", mc.TYPE_PNR)
        assert mc.result_matches("IPC-IF FIG. 21-31-04-10 - CONTROL", "NAS1", mc.TYPE_PNR)

    def test_parse_typed_manuals_accepts_pnr(self):
        mc = self._mc()
        out, err, _field = mc.parse_typed_manuals(
            ["PNR", "AMM"], ["NAS1149F0332P", "71-13-00-010-010-A"], ["垫圈", "包皮"])
        assert not err, err
        assert out[0]["type"] == "PNR" and out[0]["chapter"] == "NAS1149F0332P"


class TestPnrTargetSelection:
    """搜索件号后必须跳过 PNR 结果，取首个 IPC-MF/IF。"""

    class _Card:
        def __init__(self, text, cid="doc-1"):
            self._text = text
            self._id = cid

        def inner_text(self):
            return self._text

        def get_attribute(self, name):
            return self._id if name == "id" else None

    class _Cards:
        def __init__(self, texts):
            self._items = [TestPnrTargetSelection._Card(t, f"doc-{i}")
                           for i, t in enumerate(texts)]

        def count(self):
            return len(self._items)

        def nth(self, i):
            return self._items[i]

    @staticmethod
    def _browser():
        import browser as mod

        return mod

    def test_skips_pnr_and_picks_first_ipc(self):
        b = self._browser()
        cards = self._Cards([
            "PNR - IPC NAS1149F0332P (80205) - WASHER",
            "PNR - SM NAS1149F0332P (80205) - WASHER",
            "IPC-MF FIG. 32-21-11-14 - DRESSING",
            "IPC-IF FIG. 53-51-04-03 - MAIN STRUCTURE",
        ])
        target = b._pick_pnr_target(cards, "NAS1149F0332P")
        assert target.inner_text().startswith("IPC-MF")
        assert target.get_attribute("id") == "doc-2"

    def test_only_pnr_raises(self):
        b = self._browser()
        cards = self._Cards(["PNR - IPC X (1) - Y", "PNR - SM X (1) - Y"])
        with pytest.raises(RuntimeError) as exc:
            b._pick_pnr_target(cards, "X")
        assert "IPC-MF/IF" in str(exc.value)


class TestBuiltinAccessCode:
    """内置公开访问码保证配置包解压即用。"""

    def test_builtin_value(self):
        from reqman.config import AIRNAV_ACCESS_CODE_BUILTIN

        assert AIRNAV_ACCESS_CODE_BUILTIN == "airbus123"

    def test_tool_has_same_builtin(self):
        import main as tool

        assert tool.BUILTIN_ACCESS_CODE == "airbus123"

    def test_package_includes_credential(self):
        """打包时必须把凭据写入包根，用户无需手工创建。"""
        import io
        import zipfile

        from reqman.services.toolkit_package import build_toolkit

        zf = zipfile.ZipFile(io.BytesIO(build_toolkit("http://x")))
        assert ".access_code" in zf.namelist()
        assert zf.read(".access_code").decode("utf-8").strip() == "airbus123"


class TestPnrFrontendMeta:
    """前端类型联动必须覆盖件号（PNR）。

    历史缺陷：base.html 以 HTML_PATTERN（只有 AMM/IPC）为循环源生成
    __REQMAN_MANUAL_META__，件号不在其中——用户从 AMM 切到「件号」时
    placeholder/title 停留在 AMM 文案。
    """

    def test_meta_loop_covers_all_types(self):
        """base.html 的 meta 必须以「全类型」为循环源，而非 HTML_PATTERN。

        用模板源码断言：若循环源是 manual_pattern，件号（无 pattern）会被漏掉。
        """
        tpl = (ROOT / "src" / "reqman" / "templates" / "base.html").read_text(encoding="utf-8")
        start = tpl.index("__REQMAN_MANUAL_META__")
        block = tpl[start:start + 700]
        assert "manual_placeholder" in block, "meta 应以 manual_placeholder 为循环源"
        assert "for _type in (manual_placeholder" in block, block[:300]

    def test_pnr_meta_fields(self):
        """件号必须有占位与提示，且 pattern 为空串（无格式约束）。"""
        from reqman.services import manual_chapter as mc

        assert mc.TYPE_PNR in mc.TYPE_PLACEHOLDER
        assert mc.TYPE_PNR in mc.TYPE_HINT
        assert mc.TYPE_PNR not in mc.HTML_PATTERN
        assert "NAS1149F0332P" in mc.TYPE_PLACEHOLDER[mc.TYPE_PNR]

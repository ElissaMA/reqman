"""互换性（PNR-IPC）类型：与件号(PNR)区分，取 PNR 卡片打印互换性面板。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "airnav_pdf"))


class TestPnrIpcValidation:
    """互换性沿用件号的基础校验（无格式约束），但与 PNR 是两个类型。"""

    @staticmethod
    def _mc():
        from reqman.services import manual_chapter as mc

        return mc

    def test_type_registered(self):
        mc = self._mc()
        assert mc.TYPE_PNR_IPC == "PNR-IPC"
        assert mc.TYPE_PNR_IPC in mc.MANUAL_TYPES
        assert mc.TYPE_PNR_IPC in mc.TYPE_PLACEHOLDER
        assert mc.TYPE_PNR_IPC in mc.TYPE_HINT

    def test_no_pattern_mechanism(self):
        """前端 pattern 机制已整体移除（空 pattern 属性会锁死表单）。"""
        mc = self._mc()
        assert not hasattr(mc, "HTML_PATTERN")

    def test_accepts_real_part_numbers(self):
        mc = self._mc()
        for pn in ("245512-5", "NAS1149F0332P", "MS21042-3"):
            ok, msg = mc.validate_chapter(pn, mc.TYPE_PNR_IPC)
            assert ok, f"{pn} 应通过，实际：{msg}"

    def test_rejects_short_and_long(self):
        mc = self._mc()
        assert not mc.validate_chapter("AB", mc.TYPE_PNR_IPC)[0]
        assert not mc.validate_chapter("X" * 51, mc.TYPE_PNR_IPC)[0]

    def test_normalize_keeps_original(self):
        mc = self._mc()
        assert mc.normalize_chapter("  245512-5  ", mc.TYPE_PNR_IPC) == "245512-5"
        assert mc.normalize_chapter("nas1149f0332p", mc.TYPE_PNR_IPC) == "nas1149f0332p"

    def test_search_keyword_no_prefix(self):
        mc = self._mc()
        assert mc.search_keyword("245512-5", mc.TYPE_PNR_IPC) == "245512-5"

    def test_result_matches_pnr_card_only(self):
        """互换性只认 PNR 卡片；IPC-MF 卡片不算命中（与件号类型相反）。"""
        mc = self._mc()
        assert mc.result_matches("PNR - IPC 245512-5 (4050G) - FILTER", "245512-5", mc.TYPE_PNR_IPC)
        assert not mc.result_matches("IPC-MF FIG. 25-33-70-16 - VENT", "245512-5", mc.TYPE_PNR_IPC)

    def test_dedupe_key_distinguishes_from_pnr(self):
        """同件号在 PNR 与 PNR-IPC 下是两条独立记录，不能去重掉。"""
        mc = self._mc()
        out, err, _ = mc.parse_typed_manuals(
            ["PNR", "PNR-IPC"],
            ["245512-5", "245512-5"],
            ["件号图", "互换性"])
        assert not err, err
        assert len(out) == 2, out
        assert {x["type"] for x in out} == {"PNR", "PNR-IPC"}


class TestPnrIpcCardSelection:
    """从搜索结果里挑选 PNR 卡片（互换性面板的来源）。"""

    class _Card:
        def __init__(self, text, cid):
            self._text, self._id = text, cid

        def inner_text(self):
            return self._text

        def get_attribute(self, name):
            return self._id if name == "id" else None

    class _Cards:
        def __init__(self, texts):
            self._items = [TestPnrIpcCardSelection._Card(t, f"doc-{i}")
                           for i, t in enumerate(texts)]

        def count(self):
            return len(self._items)

        def nth(self, i):
            return self._items[i]

    @staticmethod
    def _browser():
        import browser as mod

        return mod

    def test_export_fn_exists(self):
        b = self._browser()
        assert hasattr(b, "export_pnr_interchange")
        import inspect

        sig = inspect.signature(b.export_pnr_interchange)
        for name in ("page", "base_url", "part_number", "wc", "pdf_path"):
            assert name in sig.parameters, f"缺少参数 {name}"

    def test_export_does_not_use_print_confirm(self):
        """互换性面板没有 PRINT 二次确认框——实现里不得依赖它。

        只看可执行代码（去掉注释行），避免误判说明文字。
        """
        import inspect

        b = self._browser()
        code = [ln for ln in inspect.getsource(b.export_pnr_interchange).splitlines()
                if not ln.lstrip().startswith("#")]
        src = "\n".join(code)
        assert 'name="PRINT"' not in src, "互换性页面无 PRINT 确认框，不应等待它"
        # 也不应调用文档页的就绪判据（PNR 面板不切文档视图）
        assert "wait_task_ready(" not in src, "互换性页不切文档视图，不能调用 wait_task_ready"

    def test_export_does_not_use_pick_pnr_target(self):
        """与件号类型相反：互换性要的正是 PNR 卡片，不能复用跳过 PNR 的函数。"""
        import inspect

        b = self._browser()
        src = inspect.getsource(b.export_pnr_interchange)
        assert "_pick_pnr_target" not in src

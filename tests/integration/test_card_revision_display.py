"""工卡改版原因 / 修订内容：可视化展示契约 + 接口字段。

字段由 AMRO 版本检查写入（卡片数据字段），在工卡清单的详情与编辑等页面只读展示；
编辑表单不提交这两个字段，避免人工编辑时被误覆盖。
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
JS = ROOT / "src" / "reqman" / "static" / "js" / "detail.js"
CARDS = ROOT / "src" / "reqman" / "templates" / "cards"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


class TestDetailModalShowsRevision:
    def test_render_card_reads_revision_fields(self):
        js = _read(JS)
        assert "改版原因" in js and "修订内容" in js
        assert "d.revision_reason" in js and "d.revision_content" in js
        # 空值显示 —（与编写日期一致）
        assert ("escapeHtml(d.revision_reason) || '—'" in js
                or 'escapeHtml(d.revision_reason) || "—"' in js)
        assert ("escapeHtml(d.revision_content) || '—'" in js
                or 'escapeHtml(d.revision_content) || "—"' in js)

    def test_render_card_block_after_write_date(self):
        js = _read(JS)
        i_wd = js.index("编写日期")
        i_reason = js.index("改版原因")
        i_content = js.index("修订内容")
        assert i_wd < i_reason < i_content


class TestEditPageReadOnly:
    def test_form_shows_readonly_fields(self):
        src = _read(CARDS / "form.html")
        assert 'id="revisionReasonView"' in src
        assert 'id="revisionContentView"' in src
        assert "card.revision_reason" in src and "card.revision_content" in src
        assert "readonly>" in src
        # 不参与提交：不能有 name 属性让表单把展示字段回写
        for name in ('name="revision_reason"', 'name="revision_content"'):
            assert name not in src, "编辑表单不得提交这两个字段（由 AMRO 版本检查同步写入）"

    def test_cancelled_edit_modal(self):
        src = _read(CARDS / "cancelled.html")
        assert 'id="editRevisionReason"' in src and 'id="editRevisionContent"' in src
        assert "d.revision_reason" in src and "d.revision_content" in src
        assert 'name="revision_reason"' not in src and 'name="revision_content"' not in src

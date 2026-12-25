"""前端 DOM 安全回归：锁定动态数据进入 HTML 前的转义/文本节点路径。

这些测试不执行浏览器 JS，只防止后续模板/脚本重构把已确认的安全拼接改回裸字符串。
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _normalized(rel: str) -> str:
    return " ".join(_read(rel).split())


def test_escape_html_helper_covers_html_and_attribute_contexts():
    js = _normalized("src/reqman/static/js/reqman.js")

    assert "window.escapeHtml = function" in js
    assert "[&<>\"']" in js
    for entity in ("&amp;", "&lt;", "&gt;", "&quot;", "&#39;"):
        assert entity in js


def test_reference_picker_dynamic_fields_are_escaped():
    js = _normalized("src/reqman/static/js/reqman.js")

    for snippet in (
        "escapeHtml(card.id)",
        "escapeHtml(card.task_code)",
        "escapeHtml(card.task_name)",
        "escapeHtml(card.category || '-')",
    ):
        assert snippet in js, f"工卡引用搜索动态字段未转义：{snippet}"

    # 确认弹窗必须走文本节点，不能把工卡名/工卡号当 HTML 注入。
    assert "escapeHtml(card.task_code)" in js
    assert "escapeHtml(card.task_name)" in js
    assert "textContent = options.body" in js


def test_cancelled_card_edit_rows_escape_dynamic_values():
    html = _normalized("src/reqman/templates/cards/cancelled.html")

    for snippet in (
        "escapeHtml(u)",
        "escapeHtml(v[nameKey])",
        "escapeHtml(v.part_number)",
        "escapeHtml(v.quantity)",
        "escapeHtml(v.remark)",
    ):
        assert snippet in html, f"作废工卡编辑行动态值未转义：{snippet}"


def test_manual_dropdown_escapes_server_provided_names():
    html = _normalized("src/reqman/templates/generate/form.html")

    assert "escapeHtml(name)" in html
    assert "escapeHtml(label)" in html
    assert "data-category=" in html


def test_version_check_repeat_confirmation_contract():
    upload_html = _read("src/reqman/templates/packages/upload.html")
    cards_html = _read("src/reqman/templates/cards/list.html")
    packages_bp = _read("src/reqman/blueprints/packages_bp.py")

    assert "data-report-finished-at" in upload_html
    assert "已有工卡改版清单" in upload_html
    assert "再次检查" in upload_html
    assert "取消不会重新检查或自动下载" in upload_html
    assert "existingFullVersionReport" in cards_html
    assert "再次进行全量版本检查" in cards_html
    assert "_package_version_report_info" in packages_bp
    assert "version_report_finished_at" in packages_bp

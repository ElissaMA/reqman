"""工作清单通用规范化测试。"""

from reqman.services.work_package_matcher import is_cancelled_item


def test_cancelled_mark_variants_are_consistent():
    for remark in ("撤销", " 已撤销 ", "撤销\u3000", "该工卡（撤销）", "撤销；计划变更"):
        assert is_cancelled_item({"remark": remark}) is True


def test_non_cancelled_remark_is_kept():
    for remark in ("", "正常", "暂不执行", "取消工具"):
        assert is_cancelled_item({"remark": remark}) is False


def test_cancelled_field_does_not_override_remark():
    assert is_cancelled_item({"remark": "撤销", "cancelled": False}) is True
    assert is_cancelled_item({"remark": "正常", "cancelled": True}) is False


def test_amro_condition_status_marks_revoked():
    assert is_cancelled_item({"remark": "", "condition": "D"}) is True
    assert is_cancelled_item({"remark": "", "CONDITION": "cx"}) is True
    assert is_cancelled_item({"remark": "", "condition": "N"}) is False
    assert is_cancelled_item({"remark": "", "condition": "XZ"}) is False


def test_missing_condition_is_not_cancelled():
    """正常工作包不在详情里标注状态：空值/缺字段一律按未撤销处理。"""
    for item in ({"remark": ""}, {"remark": "", "condition": ""},
                 {"remark": "", "CONDITION": "   "}):
        assert is_cancelled_item(item) is False


class TestRealAmroConditionValues:
    """按 2026-11 真实 AMRO 数据校准的取值语义（B-328K 16A / B-304J 34A 实测）。

    AMRO 只在临时变更行上带 CONDITION：328K 包 126 张卡仅 1 张有、304J 包 146 张仅 2 张有。
    """

    def test_new_status_is_not_cancelled(self):
        """EOJC-A320-52-2024-003-A 在 AMRO 明确标识为新增，CONDITION=N。"""
        assert is_cancelled_item({"remark": "", "condition": "N"}) is False

    def test_revoke_status_is_cancelled(self):
        """EOJC-A320-36-2025-002-B 在 AMRO 明确标识为撤销，CONDITION=D。"""
        assert is_cancelled_item({"remark": "", "condition": "D"}) is True

    def test_normal_rows_carry_no_condition_field(self):
        """绝大多数正常行根本没有 CONDITION 键。"""
        assert is_cancelled_item({"task_code": "N-1", "remark": ""}) is False

    def test_revision_like_value_is_treated_as_normal(self):
        """R1 等未见撤销语义的取值不得误判为撤销（实测出现过 5 次，均正常）。"""
        for value in ("R1", "R2", "N", "XZ"):
            assert is_cancelled_item({"remark": "", "condition": value}) is False

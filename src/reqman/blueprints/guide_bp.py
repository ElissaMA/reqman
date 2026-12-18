"""站内操作说明页面（/guide）。

文案维护约定：
- 用户可见的操作流程、按钮/字段、导出产物变化时，同提交更新 ``templates/guide/index.html``。
- 工具包配置步骤只在 ``templates/guide/_toolkit_setup.html`` 维护（页首与参考手册模块复用）。
- 版本徽标自动取 ``config.VERSION``；使用类型/参考手册类型分别来自 ``config.USAGE_TYPES``、
  ``services/manual_chapter``，说明页不手写死这些选项。
"""
from flask import Blueprint, render_template

from .. import config as rm_config

guide_bp = Blueprint("guide", __name__)


@guide_bp.route("/guide")
def guide():
    """操作说明页：纯静态流程说明，不依赖登录状态与业务数据。"""
    # 请求时读取模块属性（不在导入时拷贝），配置/测试改写后说明页自动同步
    return render_template("guide/index.html", usage_types=list(rm_config.USAGE_TYPES))

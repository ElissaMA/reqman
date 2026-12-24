"""后台 AMRO 查询任务的安全错误转换。"""

import httpx

from reqman.services.amro_sync.query_runner import QueryBusyError, safe_task_error


class AmroSessionExpired(RuntimeError):
    pass


class AmroBlocked(RuntimeError):
    pass


def test_unknown_network_error_hides_url_and_details():
    exc = httpx.ConnectError("https://secret.example/path?token=abc")
    code, message = safe_task_error(exc)

    assert code == "TASK_FAILED"
    assert "secret.example" not in message
    assert "token=abc" not in message
    assert "查询失败" in message


def test_known_amro_errors_map_to_safe_codes():
    code, message = safe_task_error(AmroSessionExpired("登录已失效（可能被其他登录挤掉）"))
    assert code == "LOGIN_EXPIRED"
    assert "重新运行登录脚本" in message

    code, message = safe_task_error(AmroBlocked("403 blocked"))
    assert code == "AMRO_BLOCKED"
    assert "403" not in message

    code, message = safe_task_error(QueryBusyError("busy"))
    assert code == "QUERY_BUSY"
    assert "已有查询任务进行中" in message

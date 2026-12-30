from types import SimpleNamespace
from unittest.mock import patch
import pytest
import requests

from check_connected import check_access


def test_workspace_check_is_region_specific():
    env = {"LANGSMITH_API_KEY":"test-token","LANGSMITH_ENDPOINT":"https://apac.api.smith.langchain.com",
           "LANGSMITH_WORKSPACE_ID":"test-workspace"}
    with patch("check_connected.requests.get", return_value=SimpleNamespace(status_code=200)) as get:
        check_access(env)
    assert get.call_count == 1
    assert get.call_args.args[0] == env["LANGSMITH_ENDPOINT"] + "/sessions"
    assert get.call_args.kwargs["headers"]["X-Tenant-Id"] == "test-workspace"
    assert get.call_args.kwargs["allow_redirects"] is False


@pytest.mark.parametrize("code", [401,403,500])
def test_access_failure_is_sanitized(code):
    with patch("check_connected.requests.get", return_value=SimpleNamespace(status_code=code)):
        with pytest.raises(RuntimeError, match=str(code)) as exc:
            check_access({"LANGSMITH_API_KEY":"test-token"})
    assert "test-token" not in str(exc.value)


def test_access_checks_only_official_hosts():
    with patch("check_connected.requests.get") as get, pytest.raises(RuntimeError):
        check_access({"LANGSMITH_API_KEY":"test-token","LANGSMITH_ENDPOINT":"https://example.org"})
    get.assert_not_called()


def test_unavailable_service():
    with patch("check_connected.requests.get", side_effect=requests.ConnectionError):
        with pytest.raises(RuntimeError, match="Cannot connect"):
            check_access({"LANGSMITH_API_KEY":"test-token"})

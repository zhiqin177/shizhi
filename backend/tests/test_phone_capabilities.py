"""Optional compatibility hint, inside the existing encrypted status only."""

import pytest
from conftest import PREFIX
from test_reading_devices import approve, clients, decrypt, packet, scanned, send


def check(t, device, operation="status", *, value="1", code=200):
    body = packet(device, operation)
    result = t.phone.post(PREFIX + "reading", json=body, headers={"X-Shizhi-Reader-Features": value})
    assert result.status_code == code
    assert "phone.feed.v1" not in result.text and "capabilities" not in result.text
    assert "capabilities" not in result.headers
    if code == 200:
        return decrypt(device, result, body["iv"])
    assert set(result.json()) == {"error"}


def test_opt_in_status_does_not_change_authorization_or_old_clients(paths):
    with clients(paths) as t:
        session = scanned(t)
        assert check(t, session) == {"paired": False}
        check(t, session, "projects", code=401)
        approve(t, session)
        assert send(t, session, "status") == {"paired": True}
        assert check(t, session) == {
            "paired": True,
            "capabilities": ["phone.feed.v1", "phone.projects.v1"],
        }
        assert check(t, session, "projects") == {"schema_version": "phone.projects.v1", "items": []}
        assert check(t, session, "feed")["schema_version"] == "phone.feed.v1"
        assert "capabilities" not in check(t, session, "read")
        assert check(t, session, "logout") == {"paired": False}
        check(t, session, code=401)


@pytest.mark.parametrize("value", ["", "2", "true", "1,1"])
def test_only_an_exact_feature_request_changes_the_reply(paths, value):
    with clients(paths) as t:
        session = scanned(t)
        approve(t, session)
        assert check(t, session, value=value) == {"paired": True}

import time
import pytest
from meshfu.core.auth import Auth, AuthError
from meshfu.core.store import Store


def make():
    s = Store(":memory:")
    a = Auth(s, api_token="tok")
    a.add_account("ann", "admin", "correct horse")
    return s, a


def test_sign_in_and_levels():
    s, a = make()
    with pytest.raises(AuthError):
        a.login("ann", "wrong")
    t = a.login("ann", "correct horse")
    assert a.who(t)["role"] == "admin" and a.who("tok")["role"] == "admin" and a.who("nope") is None
    a.logout(t)
    assert a.who(t) is None
    assert "pw" not in a.accounts()[0]


def test_the_last_administrator_cannot_be_removed():
    s, a = make()
    with pytest.raises(AuthError):
        a.edit_account(1, "ann", role="viewer")
    with pytest.raises(AuthError):
        a.edit_account(1, "ann", disabled=True)
    assert a.accounts()[0]["role"] == "admin" and a.accounts()[0]["disabled"] == 0


def test_break_glass_works_once_and_is_recorded():
    s, a = make()
    code = a.glass_issue("operator", 20)
    t = a.glass_redeem(code.lower(), "10.0.0.9")
    who = a.who(t)
    assert who["role"] == "operator" and who["kind"] == "breakglass" and who["expires"] - time.time() <= 20 * 60
    with pytest.raises(AuthError):
        a.glass_redeem(code)
    assert s.pref("glass_unreviewed") == 1
    whats = [r["what"] for r in s.audit_list()]
    assert "BREAK GLASS used" in whats and "break-glass code issued" in whats and "break-glass code refused" in whats
    with pytest.raises(AuthError):
        a.glass_issue("viewer")


def test_a_stale_break_glass_code_is_refused():
    s, a = make()
    code = a.glass_issue()
    s._run("UPDATE glass SET expires=?", (time.time() - 1,))
    with pytest.raises(AuthError):
        a.glass_redeem(code)

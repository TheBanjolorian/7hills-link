"""A test build lies beside the installed 7Hills Link and leaves it alone."""
import sys
import types

from sevenhills_link import install, prefs, updater


def _windows(monkeypatch, on):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    for where in ("sevenhills_link.TEST_BUILD", "sevenhills_link.install.TEST_BUILD", "sevenhills_link.updater.TEST_BUILD"):
        monkeypatch.setattr(where, on)


def test_it_does_not_offer_to_install_and_cannot(monkeypatch):
    monkeypatch.setattr(install, "is_installed_copy", lambda: False)
    _windows(monkeypatch, False)
    assert install.needs_install(False) is True
    _windows(monkeypatch, True)
    monkeypatch.setattr(install.shutil, "copyfile", lambda *a: 1 / 0)
    assert install.needs_install(False) is False and "test version" in install.install(True, True, True, True)


def test_it_does_not_touch_start_with_windows(monkeypatch):
    _windows(monkeypatch, True)
    monkeypatch.setitem(sys.modules, "winreg", types.SimpleNamespace(OpenKey=lambda *a: 1 / 0))
    assert prefs.apply_startup(True) is False and prefs.apply_startup(False) is False


def test_it_does_not_update_itself(monkeypatch):
    _windows(monkeypatch, True)
    monkeypatch.setattr(updater, "_get", lambda *a, **k: 1 / 0)
    assert updater.check() is None

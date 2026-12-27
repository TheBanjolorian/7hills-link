import pytest


@pytest.fixture(autouse=True)
def _normal_build(monkeypatch):
    """The tests describe the normal build. What a test build leaves alone: test_testbuild.py."""
    from sevenhills_link import install, updater
    monkeypatch.setattr("sevenhills_link.TEST_BUILD", False)
    monkeypatch.setattr(install, "TEST_BUILD", False)
    monkeypatch.setattr(updater, "TEST_BUILD", False)

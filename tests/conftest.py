import pytest

from speechpad import computer


@pytest.fixture(autouse=True)
def usual_computer(request, monkeypatch):
    """The machine of a build has two cores: the settings of a new installation would depend on it."""
    if "machine" not in request.fixturenames:
        monkeypatch.setattr(computer, "weak_defaults", dict)

import pytest

from src.helpers import frontend_runner
from src.helpers.exceptions import ValidationError


@pytest.mark.parametrize(
    "url,expected",
    [
        ("http://localhost:10001", 10001),
        ("http://127.0.0.1:3000", 3000),
        ("https://status.example.com:8443", 8443),
        ("http://localhost:10001/", 10001),
    ],
)
def test_get_frontend_port_reads_frontend_url(monkeypatch, url, expected):
    monkeypatch.setattr(frontend_runner.Settings, "FRONTEND_URL", url)
    assert frontend_runner.get_frontend_port() == expected


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost",
        "not-a-url",
        "http://localhost:abc",
        "http://:10001",
        "   ",
    ],
)
def test_get_frontend_port_rejects_invalid_url(monkeypatch, url):
    monkeypatch.setattr(frontend_runner.Settings, "FRONTEND_URL", url)
    with pytest.raises(ValidationError):
        frontend_runner.get_frontend_port()

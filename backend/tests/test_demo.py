import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app import config, main


def _request(ip: str) -> Request:
    return Request({"type": "http", "headers": [(b"x-forwarded-for", f"{ip}, 10.0.0.1".encode())], "client": ("10.0.0.1", 1)})


def test_rate_limit_is_per_visitor_and_only_in_demo_mode(monkeypatch):
    monkeypatch.setattr(config, "DEMO_MODE", True)
    monkeypatch.setitem(main.RATE_LIMITS, "eval", 2)
    main._hits.clear()
    for _ in range(2):
        main._rate_limit(_request("1.1.1.1"), "eval")
    with pytest.raises(HTTPException) as exc:
        main._rate_limit(_request("1.1.1.1"), "eval")
    assert exc.value.status_code == 429
    main._rate_limit(_request("2.2.2.2"), "eval")  # a different visitor is unaffected

    monkeypatch.setattr(config, "DEMO_MODE", False)
    main._rate_limit(_request("1.1.1.1"), "eval")  # no limits outside demo mode


def test_protected_collection_is_read_only(monkeypatch):
    monkeypatch.setattr(main, "_protected", {1})
    with pytest.raises(HTTPException) as exc:
        main._require_editable(1)
    assert exc.value.status_code == 403
    main._require_editable(2)

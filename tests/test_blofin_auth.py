import base64
import hashlib
import hmac
import pytest

from app.execution.blofin_auth import (
    sign_request,
    authentication_headers
)

SECRET = "fictional-test-secret"
PATH = "/api/v1/asset/balances?accountType=futures"
TIMESTAMP = "1700000000000"
NONCE = "test-nonce"


def test_get_signature():
    message = (
        "/api/v1/asset/balances?accountType=futures"
        "GET1700000000000test-nonce"
    )

    expected = base64.b64encode(
        hmac.new(
            SECRET.encode(),
            message.encode(),
            hashlib.sha256
        ).hexdigest().encode()
    ).decode()

    assert sign_request(
        SECRET, "GET", PATH, TIMESTAMP, NONCE
    ) == expected


def test_signature_changes_with_nonce():
    first = sign_request(
        SECRET, "GET", PATH, TIMESTAMP, NONCE
    )

    second = sign_request(
        SECRET, "GET", PATH, TIMESTAMP, "other-nonce"
    )

    assert first != second


def test_query_parameters_are_signed():
    first = sign_request(
        SECRET, "GET", PATH, TIMESTAMP, NONCE
    )

    second = sign_request(
        SECRET, "GET",
        "/api/v1/asset/balances?accountType=spot",
        TIMESTAMP, NONCE
    )

    assert first != second


def test_post_body_is_signed():
    path = "/api/v1/test"
    first = sign_request(
        SECRET, "POST", path,
        TIMESTAMP, NONCE, '{"size":"1"}'
    )

    second = sign_request(
        SECRET, "POST", path,
        TIMESTAMP, NONCE, '{"size":"2"}'
    )

    assert first != second


@pytest.mark.parametrize("method,path,body", [
    ("DELETE", PATH, ""),
    ("GET", "https://example.com", ""),
    ("GET", PATH, "{}")
])
def test_invalid_request(method, path, body):
    with pytest.raises(ValueError):
        sign_request(
            SECRET, method, path,
            TIMESTAMP, NONCE, body
        )


def test_missing_secret():
    with pytest.raises(ValueError):
        sign_request(
            "", "GET", PATH, TIMESTAMP, NONCE
        )


def test_invalid_timestamp():
    with pytest.raises(ValueError):
        sign_request(
            SECRET, "GET", PATH, "123", NONCE
        )


def test_headers():
    headers = authentication_headers(
        "fake-key", SECRET, "fake-passphrase",
        "GET", PATH
    )

    assert headers["ACCESS-KEY"] == "fake-key"
    assert len(headers["ACCESS-TIMESTAMP"]) == 13

    expected = sign_request(
        SECRET, "GET", PATH,
        headers["ACCESS-TIMESTAMP"],
        headers["ACCESS-NONCE"]
    )

    assert headers["ACCESS-SIGN"] == expected


def test_unique_request_nonces():
    first = authentication_headers(
        "fake-key", SECRET, "fake-passphrase",
        "GET", PATH
    )

    second = authentication_headers(
        "fake-key", SECRET, "fake-passphrase",
        "GET", PATH
    )

    assert first["ACCESS-NONCE"] != second["ACCESS-NONCE"]

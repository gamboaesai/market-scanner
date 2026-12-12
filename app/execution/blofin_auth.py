"""Offline BloFin REST authentication primitives."""

import base64
import hashlib
import hmac
import time
from uuid import uuid4


def sign_request(
    secret: str,
    method: str,
    path: str,
    timestamp: str,
    nonce: str,
    body: str = ""
) -> str:

    if not isinstance(secret, str) or not secret.strip():
        raise ValueError("Missing secret")

    if method not in ("GET", "POST"):
        raise ValueError("Invalid HTTP method")

    if not path.startswith("/api/v1/"):
        raise ValueError("Invalid API path")

    if len(timestamp) != 13 or not timestamp.isascii() or not timestamp.isdigit():
        raise ValueError("Invalid millisecond timestamp")

    if not nonce.strip():
        raise ValueError("Missing nonce")

    if not isinstance(body, str):
        raise ValueError("Body must be serialized text")

    if method == "GET" and body:
        raise ValueError("GET body must be empty")

    message = (
        path + method + timestamp + nonce + body
    )

    digest = hmac.new(
        secret.encode("utf-8"),
        message.encode("utf-8"),
        hashlib.sha256
    ).hexdigest()

    return base64.b64encode(
        digest.encode("ascii")
    ).decode("ascii")


def authentication_headers(
    api_key: str,
    secret: str,
    passphrase: str,
    method: str,
    path: str,
    body: str = ""
) -> dict:

    if not api_key.strip() or not passphrase.strip():
        raise ValueError("Missing credentials")

    timestamp = str(time.time_ns() // 1_000_000)
    nonce = str(uuid4())

    signature = sign_request(
        secret, method, path,
        timestamp, nonce, body
    )

    return {
        "ACCESS-KEY": api_key,
        "ACCESS-SIGN": signature,
        "ACCESS-TIMESTAMP": timestamp,
        "ACCESS-NONCE": nonce,
        "ACCESS-PASSPHRASE": passphrase,
        "Content-Type": "application/json"
    }

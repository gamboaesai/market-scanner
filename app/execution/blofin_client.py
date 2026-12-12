"""Read-only BloFin REST client for offline integration testing."""

import httpx

from app.execution.blofin_auth import authentication_headers


class BloFinAPIError(RuntimeError):
    pass


class BloFinClient:

    BASE_URL = "https://demo-trading-openapi.blofin.com"

    ALLOWED_PATHS = frozenset({
        "/api/v1/asset/balances?accountType=futures",
        "/api/v1/account/balance",
        "/api/v1/account/positions",
    })

    def __init__(
        self,
        api_key: str,
        secret: str,
        passphrase: str,
        *,
        transport: httpx.MockTransport,
    ):
        if not isinstance(transport, httpx.MockTransport):
            raise ValueError("Offline mock transport required")

        self._api_key = api_key
        self._secret = secret
        self._passphrase = passphrase

        self._http = httpx.Client(
            base_url=self.BASE_URL,
            timeout=10.0,
            follow_redirects=False,
            trust_env=False,
            transport=transport,
        )

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        self._http.close()

    def _get(self, path: str):

        if path not in self.ALLOWED_PATHS:
            raise ValueError("Endpoint not permitted")

        headers = authentication_headers(
            self._api_key,
            self._secret,
            self._passphrase,
            "GET",
            path,
        )

        try:
            response = self._http.get(
                path,
                headers=headers,
            )
        except httpx.RequestError:
            raise BloFinAPIError(
                "Exchange transport failure"
            ) from None

        if response.status_code != 200:
            raise BloFinAPIError(
                f"HTTP status {response.status_code}"
            )

        try:
            payload = response.json()
        except ValueError:
            raise BloFinAPIError(
                "Invalid JSON response"
            ) from None

        if not isinstance(payload, dict):
            raise BloFinAPIError(
                "Invalid response structure"
            )

        if payload.get("code") != "0":
            raise BloFinAPIError(
                "Exchange rejected request"
            )

        if "data" not in payload:
            raise BloFinAPIError(
                "Missing response data"
            )

        return payload["data"]

    def get_asset_balances(self):
        data = self._get(
            "/api/v1/asset/balances?accountType=futures"
        )
        if not isinstance(data, list):
            raise BloFinAPIError("Invalid asset balances")
        return data

    def get_account_balance(self):
        data = self._get("/api/v1/account/balance")
        if not isinstance(data, dict):
            raise BloFinAPIError("Invalid account balance")
        return data

    def get_positions(self):
        data = self._get("/api/v1/account/positions")
        if not isinstance(data, list):
            raise BloFinAPIError("Invalid positions")
        return data

import httpx
import pytest

from app.execution.blofin_client import (
    BloFinClient,
    BloFinAPIError,
)
from app.execution.blofin_auth import sign_request


def make_client(handler):
    return BloFinClient(
        "test-key",
        "test-secret",
        "test-passphrase",
        transport=httpx.MockTransport(handler),
    )


def test_account_balance():

    def handler(request):
        assert request.method == "GET"
        assert request.url.path == "/api/v1/account/balance"
        assert request.headers["ACCESS-KEY"] == "test-key"

        return httpx.Response(
            200,
            json={
                "code": "0",
                "data": {
                    "totalEquity": "100.00",
                    "details": [],
                },
            },
        )

    with make_client(handler) as client:
        assert client.get_account_balance()[
            "totalEquity"
        ] == "100.00"


def test_asset_balances_and_signature():

    def handler(request):
        path = request.url.raw_path.decode()

        assert path == (
            "/api/v1/asset/balances?accountType=futures"
        )

        expected = sign_request(
            "test-secret",
            "GET",
            path,
            request.headers["ACCESS-TIMESTAMP"],
            request.headers["ACCESS-NONCE"],
        )

        assert request.headers["ACCESS-SIGN"] == expected

        return httpx.Response(
            200,
            json={
                "code": "0",
                "data": [
                    {
                        "currency": "USDT",
                        "balance": "100.00",
                        "available": "100.00",
                    }
                ],
            },
        )

    with make_client(handler) as client:
        assert client.get_asset_balances()[0][
            "balance"
        ] == "100.00"


def test_positions():

    def handler(request):
        return httpx.Response(
            200,
            json={"code": "0", "data": []},
        )

    with make_client(handler) as client:
        assert client.get_positions() == []


@pytest.mark.parametrize("status", [401, 403, 429, 500])
def test_http_errors(status):

    def handler(request):
        return httpx.Response(status)

    with make_client(handler) as client:
        with pytest.raises(BloFinAPIError):
            client.get_account_balance()


def test_exchange_rejection():

    def handler(request):
        return httpx.Response(
            200,
            json={"code": "152405", "msg": "Rejected"},
        )

    with make_client(handler) as client:
        with pytest.raises(BloFinAPIError):
            client.get_account_balance()


def test_order_endpoint_blocked():

    def handler(request):
        pytest.fail("Unexpected HTTP request")

    with make_client(handler) as client:
        with pytest.raises(ValueError):
            client._get("/api/v1/trade/order")


def test_network_transport_blocked():
    with pytest.raises(ValueError):
        BloFinClient(
            "test-key",
            "test-secret",
            "test-passphrase",
            transport=None,
        )


def test_invalid_json():

    def handler(request):
        return httpx.Response(200, text="invalid")

    with make_client(handler) as client:
        with pytest.raises(BloFinAPIError):
            client.get_account_balance()


def test_missing_data():

    def handler(request):
        return httpx.Response(
            200,
            json={"code": "0"},
        )

    with make_client(handler) as client:
        with pytest.raises(BloFinAPIError):
            client.get_account_balance()

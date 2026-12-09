from decimal import Decimal

import httpx
import pytest

from app.execution.instruments import (
    validate_instrument,
    fetch_instruments
)


def specification(**changes):

    row = {
        "instId": "BANK-USDT",
        "baseCurrency": "BANK",
        "quoteCurrency": "USDT",
        "settleCurrency": "USDT",
        "contractValue": "10",
        "minSize": "1",
        "lotSize": "1",
        "tickSize": "0.00001",
        "maxMarketSize": "200000",
        "instType": "SWAP",
        "contractType": "linear",
        "state": "live"
    }

    row.update(changes)

    return row


def test_valid_instrument():

    instrument = validate_instrument(specification())

    assert instrument.symbol == "BANK-USDT"
    assert instrument.contract_value == Decimal("10")
    assert instrument.tick_size == Decimal("0.00001")


@pytest.mark.parametrize("requested,expected", [
    ("0", "0"),
    ("0.9", "0"),
    ("1", "1"),
    ("1.99", "1"),
    ("892.99", "892"),
    ("200001", "200000")
])
def test_contract_rounding(requested, expected):

    instrument = validate_instrument(specification())

    assert instrument.round_contracts(
        requested
    ) == Decimal(expected)


def test_fractional_lot():

    instrument = validate_instrument(
        specification(
            minSize="0.1",
            lotSize="0.1"
        )
    )

    assert instrument.round_contracts(
        "2.19"
    ) == Decimal("2.1")


def test_base_quantity():

    instrument = validate_instrument(specification())

    assert instrument.base_quantity(
        "892"
    ) == Decimal("8920")


def test_contracts_from_base():

    instrument = validate_instrument(specification())

    assert instrument.contracts_from_base(
        "8929"
    ) == Decimal("892")


def test_budget_preservation():

    instrument = validate_instrument(specification())

    budget = Decimal("100")
    price = Decimal("0.01121")

    contracts = instrument.contracts_from_base(
        budget / price
    )

    quantity = instrument.base_quantity(contracts)

    assert quantity * price <= budget
    assert contracts == Decimal("892")


@pytest.mark.parametrize("value", [
    "-1", "NaN", "Infinity"
])
def test_invalid_quantities(value):

    instrument = validate_instrument(specification())

    with pytest.raises(ValueError):
        instrument.round_contracts(value)

    with pytest.raises(ValueError):
        instrument.base_quantity(value)

    with pytest.raises(ValueError):
        instrument.contracts_from_base(value)


@pytest.mark.parametrize("field,value", [
    ("state", "suspended"),
    ("instType", "SPOT"),
    ("contractType", "inverse"),
    ("quoteCurrency", "USD"),
    ("settleCurrency", "BTC"),
    ("contractValue", "0"),
    ("minSize", "-1"),
    ("lotSize", "0"),
    ("tickSize", "NaN"),
    ("maxMarketSize", "Infinity")
])
def test_invalid_specifications(field, value):

    with pytest.raises(ValueError):

        validate_instrument(
            specification(**{field: value})
        )


def test_invalid_size_limits():

    with pytest.raises(ValueError):

        validate_instrument(
            specification(
                minSize="10",
                maxMarketSize="5"
            )
        )


def test_invalid_lot_alignment():

    with pytest.raises(ValueError):

        validate_instrument(
            specification(
                minSize="1.5",
                lotSize="1"
            )
        )


def mock_client(data, code="0"):

    return httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={
                    "code": code,
                    "data": data
                }
            )
        )
    )


def test_fetch_instruments():

    with mock_client([specification()]) as client:

        instruments = fetch_instruments(
            ["BANK-USDT"], client=client
        )

        assert instruments["BANK-USDT"].contract_value == Decimal("10")


def test_missing_instrument():

    with mock_client([]) as client:

        with pytest.raises(ValueError, match="Missing"):

            fetch_instruments(
                ["BANK-USDT"], client=client
            )


def test_duplicate_instrument():

    with mock_client([
        specification(),
        specification()
    ]) as client:

        with pytest.raises(ValueError, match="Duplicate"):

            fetch_instruments(
                ["BANK-USDT"], client=client
            )


def test_api_failure():

    with mock_client([], code="1") as client:

        with pytest.raises(RuntimeError):

            fetch_instruments(
                ["BANK-USDT"], client=client
            )


def test_empty_request():

    assert fetch_instruments([]) == {}

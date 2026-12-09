from dataclasses import dataclass
from decimal import Decimal, ROUND_DOWN

import httpx

from app.scanner import BASE_URL


def positive_decimal(value):

    number = Decimal(str(value))

    if not number.is_finite() or number <= 0:
        raise ValueError("Invalid instrument value")

    return number


@dataclass(frozen=True)
class Instrument:

    symbol: str
    base_currency: str
    quote_currency: str
    contract_value: Decimal
    min_size: Decimal
    lot_size: Decimal
    tick_size: Decimal
    max_market_size: Decimal

    def round_contracts(self, contracts):

        contracts = Decimal(str(contracts))

        if not contracts.is_finite() or contracts < 0:
            raise ValueError("Invalid contract quantity")

        contracts = min(
            contracts, self.max_market_size
        )

        rounded = (
            contracts / self.lot_size
        ).to_integral_value(
            rounding=ROUND_DOWN
        ) * self.lot_size

        if rounded < self.min_size:
            return Decimal("0")

        return rounded

    def base_quantity(self, contracts):

        contracts = Decimal(str(contracts))

        if not contracts.is_finite() or contracts < 0:
            raise ValueError("Invalid contract quantity")

        return contracts * self.contract_value

    def contracts_from_base(self, quantity):

        quantity = Decimal(str(quantity))

        if not quantity.is_finite() or quantity < 0:
            raise ValueError("Invalid base quantity")

        return self.round_contracts(
            quantity / self.contract_value
        )


def validate_instrument(row):

    if row["state"] != "live":
        raise ValueError("Instrument is not live")

    if row["instType"] != "SWAP":
        raise ValueError("Unsupported instrument type")

    if row["contractType"] != "linear":
        raise ValueError("Unsupported contract type")

    if row["quoteCurrency"] != "USDT":
        raise ValueError("Unsupported quote currency")

    if row["settleCurrency"] != "USDT":
        raise ValueError("Unsupported settlement currency")

    instrument = Instrument(
        symbol=row["instId"],
        base_currency=row["baseCurrency"],
        quote_currency=row["quoteCurrency"],
        contract_value=positive_decimal(
            row["contractValue"]
        ),
        min_size=positive_decimal(row["minSize"]),
        lot_size=positive_decimal(row["lotSize"]),
        tick_size=positive_decimal(row["tickSize"]),
        max_market_size=positive_decimal(
            row["maxMarketSize"]
        )
    )

    if instrument.min_size > instrument.max_market_size:
        raise ValueError("Invalid instrument size limits")

    if instrument.min_size % instrument.lot_size != 0:
        raise ValueError("Invalid minimum lot alignment")

    return instrument


def fetch_instruments(symbols, client=None):

    symbols = set(symbols)

    if not symbols:
        return {}

    if client is None:
        with httpx.Client(timeout=10) as session:
            return fetch_instruments(
                symbols, client=session
            )

    response = client.get(
        f"{BASE_URL}/api/v1/market/instruments"
    )

    response.raise_for_status()

    payload = response.json()

    if str(payload["code"]) != "0":
        raise RuntimeError(
            payload.get("msg", "Instrument API error")
        )

    instruments = {}

    for row in payload["data"]:

        symbol = row.get("instId")

        if symbol not in symbols:
            continue

        if symbol in instruments:
            raise ValueError(
                f"Duplicate instrument: {symbol}"
            )

        instruments[symbol] = validate_instrument(row)

    missing = symbols - instruments.keys()

    if missing:
        raise ValueError(
            f"Missing instruments: {sorted(missing)}"
        )

    return instruments

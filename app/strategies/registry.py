from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class Strategy:
    strategy_id: str
    name: str
    evaluator: Callable
    direction: str = "LONG"


class StrategyRegistry:

    def __init__(self):
        self._strategies = {}

    def register(self, strategy: Strategy):
        if strategy.strategy_id in self._strategies:
            raise ValueError(
                f"Duplicate strategy: {strategy.strategy_id}"
            )

        if not callable(strategy.evaluator):
            raise TypeError("Evaluator must be callable")

        if strategy.direction != "LONG":
            raise ValueError("Only LONG is currently supported")

        self._strategies[strategy.strategy_id] = strategy

    def get(self, strategy_id):
        return self._strategies[strategy_id]

    def all(self):
        return tuple(self._strategies.values())

    def evaluate(self, strategy_id, symbol):
        strategy = self.get(strategy_id)
        result = strategy.evaluator(symbol)

        if result.get("strategy") != strategy_id:
            raise ValueError("Strategy identity mismatch")

        if result.get("symbol") != symbol:
            raise ValueError("Symbol mismatch")

        if result.get("direction") != strategy.direction:
            raise ValueError("Direction mismatch")

        if result.get("execution") != "PAPER":
            raise ValueError("Paper execution required")

        return result

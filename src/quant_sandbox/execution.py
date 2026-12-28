"""Order execution simulation with realistic commission and slippage models."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .models import Bar, Fill, Order, OrderSide, OrderType


@dataclass(frozen=True, slots=True)
class CommissionModel:
    """Calculates total transaction commission (percentage + flat fee)."""

    rate: float = 0.001
    flat_fee: float = 0.0

    def calculate(self, quantity: float, price: float) -> float:
        notional = quantity * price
        return (notional * self.rate) + self.flat_fee


@dataclass(frozen=True, slots=True)
class SlippageModel:
    """Calculates adverse execution price slippage in basis points."""

    bps: float = 5.0

    @property
    def fraction(self) -> float:
        return self.bps / 10_000.0

    def apply(self, price: float, side: OrderSide) -> tuple[float, float]:
        """Return (adjusted_price, per_unit_slippage_cost)."""
        if self.bps == 0.0:
            return price, 0.0
        delta = price * self.fraction
        if side == OrderSide.BUY:
            return price + delta, delta
        return max(price - delta, 1e-9), delta


class OrderSimulator:
    """Evaluates pending orders against an incoming OHLCV bar without look-ahead."""

    def __init__(
        self,
        commission_model: Optional[CommissionModel] = None,
        slippage_model: Optional[SlippageModel] = None,
    ) -> None:
        self.commission_model = commission_model or CommissionModel()
        self.slippage_model = slippage_model or SlippageModel()

    def try_fill(self, order: Order, bar: Bar) -> Optional[Fill]:
        """Return a Fill if the order triggers on `bar`, otherwise None."""
        if order.symbol != bar.symbol:
            return None

        raw_price = self._determine_trigger_price(order, bar)
        if raw_price is None:
            return None

        # Limit orders guarantee execution at limit_price or better (no adverse slippage beyond limit).
        if order.order_type == OrderType.LIMIT:
            fill_price = raw_price
            slippage_per_unit = 0.0
        else:
            fill_price, slippage_per_unit = self.slippage_model.apply(raw_price, order.side)

        commission = self.commission_model.calculate(order.quantity, fill_price)
        slippage_cost = slippage_per_unit * order.quantity

        return Fill(
            order_id=order.order_id,
            symbol=order.symbol,
            side=order.side,
            quantity=order.quantity,
            fill_price=fill_price,
            commission=commission,
            slippage_cost=slippage_cost,
            timestamp=bar.timestamp,
            tag=order.tag,
        )

    @staticmethod
    def _determine_trigger_price(order: Order, bar: Bar) -> Optional[float]:
        if order.order_type == OrderType.MARKET:
            return bar.open

        if order.order_type == OrderType.LIMIT:
            assert order.limit_price is not None
            if order.side == OrderSide.BUY:
                if bar.open <= order.limit_price:
                    return bar.open
                if bar.low <= order.limit_price:
                    return order.limit_price
                return None
            else:
                if bar.open >= order.limit_price:
                    return bar.open
                if bar.high >= order.limit_price:
                    return order.limit_price
                return None

        if order.order_type == OrderType.STOP:
            assert order.stop_price is not None
            if order.side == OrderSide.SELL:
                if bar.open <= order.stop_price:
                    return bar.open
                if bar.low <= order.stop_price:
                    return order.stop_price
                return None
            else:
                if bar.open >= order.stop_price:
                    return bar.open
                if bar.high >= order.stop_price:
                    return order.stop_price
                return None

        raise ValueError(f"Unsupported order type: {order.order_type}")

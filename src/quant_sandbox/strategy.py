"""Base Strategy interface and look-ahead-safe StrategyContext."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional, Sequence

from .models import BacktestConfig, Bar, Fill, Order, OrderSide, OrderStatus, OrderType
from .portfolio import Portfolio


class StrategyContext:
    """Controlled interface exposed to strategies during bar-by-bar execution.

    Exposes only historical bars up to the current bar index (preventing
    look-ahead bias) and queues new orders for execution on subsequent bars.
    """

    def __init__(
        self,
        all_bars: Sequence[Bar],
        portfolio: Portfolio,
        config: BacktestConfig,
    ) -> None:
        self._all_bars = all_bars
        self._portfolio = portfolio
        self._config = config
        self._current_idx: int = -1
        self._mark_prices: dict[str, float] = {}
        self._pending_orders: list[Order] = []
        self._staged_orders: list[Order] = []
        self._order_seq: int = 0

    def _advance(self, idx: int, bar: Bar) -> None:
        self._current_idx = idx
        self._mark_prices[bar.symbol] = bar.close

    def _flush_staged_orders(self) -> None:
        if self._staged_orders:
            self._pending_orders.extend(self._staged_orders)
            self._staged_orders.clear()

    @property
    def current_bar(self) -> Bar:
        if self._current_idx < 0:
            raise RuntimeError("No bar has been processed yet")
        return self._all_bars[self._current_idx]

    @property
    def cash(self) -> float:
        return self._portfolio.cash

    @property
    def equity(self) -> float:
        return self._portfolio.total_equity(self._mark_prices)

    @property
    def open_orders(self) -> tuple[Order, ...]:
        return tuple(self._pending_orders)

    def history(self, lookback: Optional[int] = None) -> tuple[Bar, ...]:
        """Return historical bars up to and including the current bar only."""
        if self._current_idx < 0:
            return ()
        end = self._current_idx + 1
        start = 0 if lookback is None else max(0, end - lookback)
        return tuple(self._all_bars[start:end])

    def closes(self, lookback: Optional[int] = None) -> list[float]:
        """Return closing prices up to the current bar only."""
        return [b.close for b in self.history(lookback)]

    def position_qty(self, symbol: str) -> float:
        return self._portfolio.position_qty(symbol)

    def has_position(self, symbol: str) -> bool:
        return self.position_qty(symbol) > 1e-9

    def _next_order_id(self) -> str:
        self._order_seq += 1
        return f"ORD-{self._order_seq:06d}"

    def submit_order(
        self,
        symbol: str,
        side: OrderSide,
        quantity: float,
        order_type: OrderType = OrderType.MARKET,
        limit_price: Optional[float] = None,
        stop_price: Optional[float] = None,
        tag: str = "",
    ) -> Order:
        """Stage a new order to be eligible for execution starting on the next bar."""
        created_at = self.current_bar.timestamp if self._current_idx >= 0 else None
        order = Order(
            order_id=self._next_order_id(),
            symbol=symbol,
            side=side,
            quantity=float(quantity),
            order_type=order_type,
            limit_price=limit_price,
            stop_price=stop_price,
            created_at=created_at,
            tag=tag,
        )
        self._staged_orders.append(order)
        return order

    def buy_market(self, symbol: str, quantity: float, tag: str = "") -> Order:
        return self.submit_order(symbol, OrderSide.BUY, quantity, OrderType.MARKET, tag=tag)

    def sell_market(self, symbol: str, quantity: float, tag: str = "") -> Order:
        return self.submit_order(symbol, OrderSide.SELL, quantity, OrderType.MARKET, tag=tag)

    def buy_limit(self, symbol: str, quantity: float, limit_price: float, tag: str = "") -> Order:
        return self.submit_order(
            symbol, OrderSide.BUY, quantity, OrderType.LIMIT, limit_price=limit_price, tag=tag
        )

    def sell_limit(self, symbol: str, quantity: float, limit_price: float, tag: str = "") -> Order:
        return self.submit_order(
            symbol, OrderSide.SELL, quantity, OrderType.LIMIT, limit_price=limit_price, tag=tag
        )

    def sell_stop(self, symbol: str, quantity: float, stop_price: float, tag: str = "") -> Order:
        return self.submit_order(
            symbol, OrderSide.SELL, quantity, OrderType.STOP, stop_price=stop_price, tag=tag
        )

    def buy_stop(self, symbol: str, quantity: float, stop_price: float, tag: str = "") -> Order:
        return self.submit_order(
            symbol, OrderSide.BUY, quantity, OrderType.STOP, stop_price=stop_price, tag=tag
        )

    def buy_pct_cash(self, symbol: str, pct: float = 0.95, reference_price: Optional[float] = None, tag: str = "") -> Optional[Order]:
        """Size a market buy using a fraction of available cash (accounting for fees & slippage buffer)."""
        if not (0 < pct <= 1.0):
            raise ValueError("pct must be in (0, 1.0]")
        price = reference_price or self._mark_prices.get(symbol)
        if price is None or price <= 0:
            return None

        budget = self.cash * pct
        slip_factor = 1.0 + (self._config.slippage_bps / 10_000.0)
        effective_unit_cost = price * slip_factor * (1.0 + self._config.commission_rate)
        available_for_notional = max(0.0, budget - self._config.flat_commission)
        qty = available_for_notional / effective_unit_cost
        if qty <= 1e-9:
            return None
        return self.buy_market(symbol, qty, tag=tag)

    def close_position(self, symbol: str, tag: str = "close") -> Optional[Order]:
        """Submit a market sell for the entire open position in `symbol`."""
        qty = self.position_qty(symbol)
        if qty <= 1e-9:
            return None
        return self.sell_market(symbol, qty, tag=tag)

    def cancel_order(self, order_id: str) -> bool:
        """Cancel a pending order by ID."""
        for idx, order in enumerate(self._pending_orders):
            if order.order_id == order_id:
                order.status = OrderStatus.CANCELLED
                self._pending_orders.pop(idx)
                return True
        return False

    def cancel_all(self, symbol: Optional[str] = None) -> int:
        """Cancel all pending orders (optionally filtered by symbol)."""
        kept: list[Order] = []
        cancelled = 0
        for order in self._pending_orders:
            if symbol is None or order.symbol == symbol:
                order.status = OrderStatus.CANCELLED
                cancelled += 1
            else:
                kept.append(order)
        self._pending_orders = kept
        return cancelled


class Strategy(ABC):
    """Abstract base class for user-defined and built-in trading strategies."""

    name: str = "BaseStrategy"

    def on_start(self, ctx: StrategyContext) -> None:
        """Optional hook called once before the first bar."""

    @abstractmethod
    def on_bar(self, ctx: StrategyContext, bar: Bar) -> None:
        """Called once per market bar in strict chronological order."""

    def on_fill(self, ctx: StrategyContext, fill: Fill) -> None:
        """Optional hook called whenever an order executes."""

    def on_end(self, ctx: StrategyContext) -> None:
        """Optional hook called once after the final bar."""

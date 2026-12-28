"""Simple Moving Average (SMA) Crossover strategy with optional stop-loss."""

from __future__ import annotations

from typing import Optional

from ..models import Bar, Fill, OrderSide
from ..strategy import Strategy, StrategyContext


class SmaCrossoverStrategy(Strategy):
    """Enters long when fast SMA crosses above slow SMA; exits on bearish cross or stop-loss."""

    def __init__(
        self,
        fast_window: int = 10,
        slow_window: int = 30,
        allocation_pct: float = 0.95,
        stop_loss_pct: Optional[float] = 0.05,
    ) -> None:
        if fast_window <= 0 or slow_window <= 0:
            raise ValueError("SMA windows must be positive")
        if fast_window >= slow_window:
            raise ValueError("fast_window must be smaller than slow_window")
        if not (0 < allocation_pct <= 1.0):
            raise ValueError("allocation_pct must be in (0, 1.0]")
        if stop_loss_pct is not None and not (0 < stop_loss_pct < 1.0):
            raise ValueError("stop_loss_pct must be in (0, 1.0)")

        self.fast_window = fast_window
        self.slow_window = slow_window
        self.allocation_pct = allocation_pct
        self.stop_loss_pct = stop_loss_pct
        self.name = f"SMA_Crossover({fast_window}/{slow_window})"
        self._prev_fast: Optional[float] = None
        self._prev_slow: Optional[float] = None

    def on_bar(self, ctx: StrategyContext, bar: Bar) -> None:
        closes = ctx.closes(self.slow_window)
        if len(closes) < self.slow_window:
            return

        fast_sma = sum(closes[-self.fast_window:]) / self.fast_window
        slow_sma = sum(closes) / self.slow_window

        if self._prev_fast is not None and self._prev_slow is not None:
            bullish_cross = self._prev_fast <= self._prev_slow and fast_sma > slow_sma
            bearish_cross = self._prev_fast >= self._prev_slow and fast_sma < slow_sma

            if bullish_cross and not ctx.has_position(bar.symbol):
                ctx.cancel_all(bar.symbol)
                ctx.buy_pct_cash(bar.symbol, pct=self.allocation_pct, reference_price=bar.close, tag="sma_bull_cross")

            elif bearish_cross and ctx.has_position(bar.symbol):
                ctx.cancel_all(bar.symbol)
                ctx.close_position(bar.symbol, tag="sma_bear_cross")

        self._prev_fast = fast_sma
        self._prev_slow = slow_sma

    def on_fill(self, ctx: StrategyContext, fill: Fill) -> None:
        if fill.side == OrderSide.BUY and self.stop_loss_pct is not None:
            stop_price = fill.fill_price * (1.0 - self.stop_loss_pct)
            ctx.sell_stop(fill.symbol, fill.quantity, stop_price=stop_price, tag="stop_loss")

"""RSI Mean-Reversion strategy with optional stop-loss."""

from __future__ import annotations

from typing import Optional

from ..models import Bar, Fill, OrderSide
from ..strategy import Strategy, StrategyContext


def compute_rsi(closes: list[float], period: int = 14) -> Optional[float]:
    """Compute Wilder-style RSI from a list of closing prices."""
    if len(closes) < period + 1:
        return None
    deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gains = [max(d, 0.0) for d in deltas[:period]]
    losses = [abs(min(d, 0.0)) for d in deltas[:period]]

    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period

    for d in deltas[period:]:
        gain = max(d, 0.0)
        loss = abs(min(d, 0.0))
        avg_gain = ((avg_gain * (period - 1)) + gain) / period
        avg_loss = ((avg_loss * (period - 1)) + loss) / period

    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


class RsiMeanReversionStrategy(Strategy):
    """Buys when RSI dips below oversold threshold and exits above overbought threshold."""

    def __init__(
        self,
        period: int = 14,
        oversold: float = 30.0,
        overbought: float = 70.0,
        allocation_pct: float = 0.95,
        stop_loss_pct: Optional[float] = 0.06,
    ) -> None:
        if period <= 1:
            raise ValueError("RSI period must be > 1")
        if not (0 < oversold < overbought < 100):
            raise ValueError("Require 0 < oversold < overbought < 100")

        self.period = period
        self.oversold = oversold
        self.overbought = overbought
        self.allocation_pct = allocation_pct
        self.stop_loss_pct = stop_loss_pct
        self.name = f"RSI_MeanReversion({period}, {oversold}/{overbought})"

    def on_bar(self, ctx: StrategyContext, bar: Bar) -> None:
        closes = ctx.closes(self.period * 4)
        rsi = compute_rsi(closes, self.period)
        if rsi is None:
            return

        if rsi <= self.oversold and not ctx.has_position(bar.symbol):
            ctx.cancel_all(bar.symbol)
            ctx.buy_pct_cash(bar.symbol, pct=self.allocation_pct, reference_price=bar.close, tag="rsi_oversold")
        elif rsi >= self.overbought and ctx.has_position(bar.symbol):
            ctx.cancel_all(bar.symbol)
            ctx.close_position(bar.symbol, tag="rsi_overbought")

    def on_fill(self, ctx: StrategyContext, fill: Fill) -> None:
        if fill.side == OrderSide.BUY and self.stop_loss_pct is not None:
            stop_price = fill.fill_price * (1.0 - self.stop_loss_pct)
            ctx.sell_stop(fill.symbol, fill.quantity, stop_price=stop_price, tag="stop_loss")

"""Compiles a declarative StrategySpec (JSON) into a Phase 1 Strategy."""

from __future__ import annotations

from collections import deque
from typing import Optional

from .models import Bar, Fill, OrderSide
from .schema import IndicatorSpec, RuleCondition, RuleGroup, StrategySpec
from .strategy import Strategy, StrategyContext


class _IncrementalIndicator:
    """Maintains chronological indicator state bar-by-bar with zero look-ahead."""

    def __init__(self, spec: IndicatorSpec) -> None:
        self.spec = spec
        self.prev_value: Optional[float] = None
        self.curr_value: Optional[float] = None
        self._prices: deque[float] = deque(maxlen=spec.period + 1)
        self._ema: Optional[float] = None
        self._rsi_avg_gain: Optional[float] = None
        self._rsi_avg_loss: Optional[float] = None
        self._rsi_gains: list[float] = []
        self._rsi_losses: list[float] = []
        self._last_price: Optional[float] = None

    def update(self, bar: Bar) -> Optional[float]:
        self.prev_value = self.curr_value
        price = getattr(bar, self.spec.source)
        self._prices.append(price)
        p = self.spec.period

        if self.spec.type == "SMA":
            if len(self._prices) >= p:
                vals = list(self._prices)[-p:]
                self.curr_value = sum(vals) / p

        elif self.spec.type == "EMA":
            if self._ema is None:
                if len(self._prices) >= p:
                    vals = list(self._prices)[-p:]
                    self._ema = sum(vals) / p
                    self.curr_value = self._ema
            else:
                k = 2.0 / (p + 1.0)
                self._ema = (price * k) + (self._ema * (1.0 - k))
                self.curr_value = self._ema

        elif self.spec.type == "ROC":
            if len(self._prices) == p + 1:
                old = self._prices[0]
                self.curr_value = ((price - old) / old) * 100.0 if old != 0 else 0.0

        elif self.spec.type == "RSI":
            if self._last_price is not None:
                delta = price - self._last_price
                gain = max(delta, 0.0)
                loss = abs(min(delta, 0.0))

                if self._rsi_avg_gain is None:
                    self._rsi_gains.append(gain)
                    self._rsi_losses.append(loss)
                    if len(self._rsi_gains) == p:
                        self._rsi_avg_gain = sum(self._rsi_gains) / p
                        self._rsi_avg_loss = sum(self._rsi_losses) / p
                        self.curr_value = self._compute_rsi(self._rsi_avg_gain, self._rsi_avg_loss)
                else:
                    assert self._rsi_avg_loss is not None
                    self._rsi_avg_gain = ((self._rsi_avg_gain * (p - 1)) + gain) / p
                    self._rsi_avg_loss = ((self._rsi_avg_loss * (p - 1)) + loss) / p
                    self.curr_value = self._compute_rsi(self._rsi_avg_gain, self._rsi_avg_loss)

            self._last_price = price

        return self.curr_value

    @staticmethod
    def _compute_rsi(avg_gain: float, avg_loss: float) -> float:
        if avg_loss <= 1e-12:
            return 100.0
        rs = avg_gain / avg_loss
        return 100.0 - (100.0 / (1.0 + rs))


class JsonRuleStrategy(Strategy):
    """Executes any validated StrategySpec inside the Phase 1 BacktestEngine."""

    def __init__(self, spec: StrategySpec) -> None:
        self.spec = spec
        self.name = spec.name
        self._indicators: dict[str, _IncrementalIndicator] = {
            ind.id: _IncrementalIndicator(ind) for ind in spec.indicators
        }
        self._prev_bar: Optional[Bar] = None

    def on_bar(self, ctx: StrategyContext, bar: Bar) -> None:
        for ind in self._indicators.values():
            ind.update(bar)

        has_pos = ctx.has_position(bar.symbol)

        if not has_pos:
            if self._eval_group(self.spec.entry_rules, bar):
                ctx.cancel_all(bar.symbol)
                ctx.buy_pct_cash(
                    bar.symbol,
                    pct=self.spec.risk.allocation_pct,
                    reference_price=bar.close,
                    tag="rule_entry",
                )
        else:
            if self.spec.exit_rules.conditions and self._eval_group(self.spec.exit_rules, bar):
                ctx.cancel_all(bar.symbol)
                ctx.close_position(bar.symbol, tag="rule_exit")

        self._prev_bar = bar

    def on_fill(self, ctx: StrategyContext, fill: Fill) -> None:
        if fill.side == OrderSide.BUY:
            if self.spec.risk.stop_loss_pct is not None:
                stop_price = fill.fill_price * (1.0 - self.spec.risk.stop_loss_pct)
                ctx.sell_stop(fill.symbol, fill.quantity, stop_price=stop_price, tag="stop_loss")
            if self.spec.risk.take_profit_pct is not None:
                tp_price = fill.fill_price * (1.0 + self.spec.risk.take_profit_pct)
                ctx.sell_limit(fill.symbol, fill.quantity, limit_price=tp_price, tag="take_profit")
        elif fill.side == OrderSide.SELL:
            # OCO cleanup: cancel companion stop-loss or take-profit when position exits
            ctx.cancel_all(fill.symbol)

    def _eval_group(self, group: RuleGroup, bar: Bar) -> bool:
        if not group.conditions:
            return False
        results = [self._eval_condition(c, bar) for c in group.conditions]
        return all(results) if group.logic == "AND" else any(results)

    def _eval_condition(self, cond: RuleCondition, bar: Bar) -> bool:
        curr_l, prev_l = self._resolve_operand(cond.left, bar)
        curr_r, prev_r = self._resolve_operand(cond.right, bar)
        if curr_l is None or curr_r is None:
            return False

        op = cond.operator
        if op == ">":
            return curr_l > curr_r
        if op == "<":
            return curr_l < curr_r
        if op == ">=":
            return curr_l >= curr_r
        if op == "<=":
            return curr_l <= curr_r
        if op == "crosses_above":
            return prev_l is not None and prev_r is not None and prev_l <= prev_r and curr_l > curr_r
        if op == "crosses_below":
            return prev_l is not None and prev_r is not None and prev_l >= prev_r and curr_l < curr_r
        return False

    def _resolve_operand(self, ref: str | float | int, bar: Bar) -> tuple[Optional[float], Optional[float]]:
        if isinstance(ref, (int, float)):
            val = float(ref)
            return val, val

        try:
            val = float(ref)
            return val, val
        except ValueError:
            pass

        if ref.startswith("price."):
            field = ref.split(".", 1)[1]
            curr = float(getattr(bar, field))
            prev = float(getattr(self._prev_bar, field)) if self._prev_bar is not None else None
            return curr, prev

        if ref in {"close", "open", "high", "low"}:
            curr = float(getattr(bar, ref))
            prev = float(getattr(self._prev_bar, ref)) if self._prev_bar is not None else None
            return curr, prev

        ind = self._indicators.get(ref)
        if ind is None:
            return None, None
        return ind.curr_value, ind.prev_value

"""Virtual portfolio ledger tracking cash, positions, fills, and closed trades."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from .models import EquityPoint, Fill, OrderSide, Position, Trade


class Portfolio:
    """Maintains cash balance, open positions, trade history, and equity curve."""

    def __init__(self, initial_capital: float) -> None:
        if initial_capital <= 0:
            raise ValueError("initial_capital must be positive")
        self.initial_capital = float(initial_capital)
        self.cash = float(initial_capital)
        self.positions: dict[str, Position] = {}
        self.entry_tags: dict[str, str] = {}
        self.trades: list[Trade] = []
        self.fills: list[Fill] = []
        self.equity_curve: list[EquityPoint] = []
        self.total_commissions: float = 0.0
        self._peak_equity: float = float(initial_capital)

    def get_position(self, symbol: str) -> Optional[Position]:
        return self.positions.get(symbol)

    def position_qty(self, symbol: str) -> float:
        pos = self.positions.get(symbol)
        return pos.quantity if pos is not None else 0.0

    def can_apply_fill(self, fill: Fill) -> tuple[bool, Optional[str]]:
        """Validate whether cash or position is sufficient for this fill."""
        if fill.side == OrderSide.BUY:
            required = (fill.quantity * fill.fill_price) + fill.commission
            if required > self.cash + 1e-9:
                return False, f"Insufficient cash: need {required:.2f}, have {self.cash:.2f}"
            return True, None

        pos = self.positions.get(fill.symbol)
        held = pos.quantity if pos is not None else 0.0
        if fill.quantity > held + 1e-9:
            return False, f"Insufficient position to sell {fill.quantity:.4f} {fill.symbol} (held {held:.4f})"
        return True, None

    def apply_fill(self, fill: Fill) -> None:
        """Apply a validated fill to the portfolio ledger."""
        ok, reason = self.can_apply_fill(fill)
        if not ok:
            raise ValueError(reason or "Cannot apply fill")

        self.fills.append(fill)
        self.total_commissions += fill.commission

        if fill.side == OrderSide.BUY:
            self._handle_buy(fill)
        else:
            self._handle_sell(fill)

    def _handle_buy(self, fill: Fill) -> None:
        cost = (fill.quantity * fill.fill_price) + fill.commission
        self.cash = max(0.0, self.cash - cost)

        existing = self.positions.get(fill.symbol)
        if existing is None:
            self.positions[fill.symbol] = Position(
                symbol=fill.symbol,
                quantity=fill.quantity,
                avg_entry_price=fill.fill_price,
                entry_time=fill.timestamp,
                entry_commission=fill.commission,
            )
            self.entry_tags[fill.symbol] = fill.tag
        else:
            total_qty = existing.quantity + fill.quantity
            weighted_price = (
                (existing.quantity * existing.avg_entry_price)
                + (fill.quantity * fill.fill_price)
            ) / total_qty
            existing.quantity = total_qty
            existing.avg_entry_price = weighted_price
            existing.entry_commission += fill.commission

    def _handle_sell(self, fill: Fill) -> None:
        existing = self.positions[fill.symbol]
        sell_qty = min(fill.quantity, existing.quantity)
        proceeds = (sell_qty * fill.fill_price) - fill.commission
        self.cash += proceeds

        # Allocate entry commission proportionally if selling part of a position.
        ratio = sell_qty / existing.quantity
        allocated_entry_comm = existing.entry_commission * ratio
        total_comm = allocated_entry_comm + fill.commission

        gross_pnl = (fill.fill_price - existing.avg_entry_price) * sell_qty
        net_pnl = gross_pnl - total_comm
        entry_notional = existing.avg_entry_price * sell_qty
        return_pct = (net_pnl / (entry_notional + allocated_entry_comm)) * 100.0 if entry_notional > 0 else 0.0

        self.trades.append(
            Trade(
                symbol=fill.symbol,
                quantity=sell_qty,
                entry_time=existing.entry_time,
                exit_time=fill.timestamp,
                entry_price=existing.avg_entry_price,
                exit_price=fill.fill_price,
                commission_total=total_comm,
                gross_pnl=gross_pnl,
                net_pnl=net_pnl,
                return_pct=return_pct,
                entry_tag=self.entry_tags.get(fill.symbol, ""),
                exit_tag=fill.tag,
            )
        )

        remaining_qty = existing.quantity - sell_qty
        if remaining_qty <= 1e-9:
            del self.positions[fill.symbol]
            self.entry_tags.pop(fill.symbol, None)
        else:
            existing.quantity = remaining_qty
            existing.entry_commission -= allocated_entry_comm

    def total_equity(self, mark_prices: dict[str, float]) -> float:
        positions_val = sum(
            pos.quantity * mark_prices.get(sym, pos.avg_entry_price)
            for sym, pos in self.positions.items()
        )
        return self.cash + positions_val

    def record_equity(self, timestamp: datetime, mark_prices: dict[str, float]) -> EquityPoint:
        positions_val = sum(
            pos.quantity * mark_prices.get(sym, pos.avg_entry_price)
            for sym, pos in self.positions.items()
        )
        equity = self.cash + positions_val
        if equity > self._peak_equity:
            self._peak_equity = equity
        drawdown_pct = ((self._peak_equity - equity) / self._peak_equity) * 100.0 if self._peak_equity > 0 else 0.0

        point = EquityPoint(
            timestamp=timestamp,
            cash=self.cash,
            positions_value=positions_val,
            equity=equity,
            drawdown_pct=drawdown_pct,
        )
        self.equity_curve.append(point)
        return point

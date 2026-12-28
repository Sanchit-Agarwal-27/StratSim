from datetime import datetime, timedelta, timezone
import pytest

from quant_sandbox.models import Fill, OrderSide
from quant_sandbox.portfolio import Portfolio


def ts(day: int) -> datetime:
    return datetime(2025, 1, day, 9, 30, tzinfo=timezone.utc)


def test_portfolio_buy_partial_sell_and_realized_pnl():
    p = Portfolio(initial_capital=10_000.0)

    # Buy 10 @ 100, commission 10 -> cash = 10000 - 1010 = 8990
    p.apply_fill(Fill("1", "AAPL", OrderSide.BUY, 10, 100.0, 10.0, 0.0, ts(1)))
    assert p.cash == pytest.approx(8990.0)
    assert p.position_qty("AAPL") == pytest.approx(10.0)

    # Buy 10 more @ 120, commission 12 -> cash = 8990 - 1212 = 7778, avg_price = 110, entry_comm = 22
    p.apply_fill(Fill("2", "AAPL", OrderSide.BUY, 10, 120.0, 12.0, 0.0, ts(2)))
    assert p.cash == pytest.approx(7778.0)
    pos = p.get_position("AAPL")
    assert pos is not None
    assert pos.avg_entry_price == pytest.approx(110.0)
    assert pos.entry_commission == pytest.approx(22.0)

    # Sell 10 @ 130, commission 13 -> gross = (130 - 110) * 10 = 200; alloc_entry_comm = 11; net = 200 - 24 = 176
    p.apply_fill(Fill("3", "AAPL", OrderSide.SELL, 10, 130.0, 13.0, 0.0, ts(3)))
    assert p.cash == pytest.approx(7778.0 + 1300.0 - 13.0)
    assert len(p.trades) == 1
    t = p.trades[0]
    assert t.gross_pnl == pytest.approx(200.0)
    assert t.commission_total == pytest.approx(24.0)
    assert t.net_pnl == pytest.approx(176.0)
    assert p.position_qty("AAPL") == pytest.approx(10.0)


def test_portfolio_rejects_insufficient_cash_and_oversell():
    p = Portfolio(initial_capital=500.0)

    ok, reason = p.can_apply_fill(Fill("1", "AAPL", OrderSide.BUY, 10, 100.0, 0.0, 0.0, ts(1)))
    assert not ok and "Insufficient cash" in (reason or "")

    ok2, reason2 = p.can_apply_fill(Fill("2", "AAPL", OrderSide.SELL, 1, 100.0, 0.0, 0.0, ts(1)))
    assert not ok2 and "Insufficient position" in (reason2 or "")

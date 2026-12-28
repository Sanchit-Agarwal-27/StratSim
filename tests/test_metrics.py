from datetime import datetime, timedelta, timezone
import pytest

from quant_sandbox.metrics import compute_metrics
from quant_sandbox.models import EquityPoint, Trade


def test_metrics_computation():
    base = datetime(2025, 1, 1, tzinfo=timezone.utc)
    curve = [
        EquityPoint(base + timedelta(days=0), cash=10_000, positions_value=0, equity=10_000, drawdown_pct=0.0),
        EquityPoint(base + timedelta(days=1), cash=12_000, positions_value=0, equity=12_000, drawdown_pct=0.0),
        EquityPoint(base + timedelta(days=2), cash=9_000, positions_value=0, equity=9_000, drawdown_pct=25.0),
        EquityPoint(base + timedelta(days=3), cash=11_000, positions_value=0, equity=11_000, drawdown_pct=8.333333),
    ]
    trades = [
        Trade("DEMO", 10, base, base + timedelta(days=1), 100, 300, 10, 2000, 1990, 19.9),
        Trade("DEMO", 10, base + timedelta(days=1), base + timedelta(days=2), 300, 201, 10, -990, -1000, -33.3),
    ]
    m = compute_metrics(10_000.0, curve, trades, total_commissions=20.0)
    assert m.total_return_pct == pytest.approx(10.0)
    assert m.max_drawdown_pct == pytest.approx(25.0)
    assert m.total_trades == 2
    assert m.winning_trades == 1
    assert m.losing_trades == 1
    assert m.win_rate_pct == pytest.approx(50.0)
    assert m.profit_factor == pytest.approx(1.99)
    assert m.avg_trade_pnl == pytest.approx(495.0)

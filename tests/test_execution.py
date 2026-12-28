from datetime import datetime, timezone
import pytest

from quant_sandbox.execution import CommissionModel, OrderSimulator, SlippageModel
from quant_sandbox.models import Bar, Order, OrderSide, OrderType


def make_bar(open_p: float, high_p: float, low_p: float, close_p: float) -> Bar:
    return Bar(
        timestamp=datetime(2025, 1, 2, 9, 30, tzinfo=timezone.utc),
        symbol="AAPL",
        open=open_p,
        high=high_p,
        low=low_p,
        close=close_p,
        volume=1000.0,
    )


def test_market_order_applies_adverse_slippage_and_commission():
    sim = OrderSimulator(
        commission_model=CommissionModel(rate=0.001, flat_fee=1.0),
        slippage_model=SlippageModel(bps=10.0),  # 0.1%
    )
    bar = make_bar(100.0, 105.0, 99.0, 102.0)

    buy = Order(order_id="1", symbol="AAPL", side=OrderSide.BUY, quantity=10, order_type=OrderType.MARKET)
    buy_fill = sim.try_fill(buy, bar)
    assert buy_fill is not None
    assert buy_fill.fill_price == pytest.approx(100.10)
    assert buy_fill.commission == pytest.approx(10 * 100.10 * 0.001 + 1.0)

    sell = Order(order_id="2", symbol="AAPL", side=OrderSide.SELL, quantity=10, order_type=OrderType.MARKET)
    sell_fill = sim.try_fill(sell, bar)
    assert sell_fill is not None
    assert sell_fill.fill_price == pytest.approx(99.90)


def test_limit_buy_and_gap_down_improvement():
    sim = OrderSimulator(CommissionModel(rate=0.0), SlippageModel(bps=10.0))

    # Intrabar dip reaches limit 98 -> fills at 98 (no adverse slippage beyond limit)
    bar1 = make_bar(100.0, 101.0, 97.5, 99.0)
    order = Order(order_id="1", symbol="AAPL", side=OrderSide.BUY, quantity=5, order_type=OrderType.LIMIT, limit_price=98.0)
    fill1 = sim.try_fill(order, bar1)
    assert fill1 is not None
    assert fill1.fill_price == pytest.approx(98.0)

    # Gap down below limit -> fills at open (95.0)
    bar2 = make_bar(95.0, 96.0, 94.0, 95.5)
    fill2 = sim.try_fill(order, bar2)
    assert fill2 is not None
    assert fill2.fill_price == pytest.approx(95.0)

    # Price never touches limit -> None
    bar3 = make_bar(100.0, 102.0, 99.0, 101.0)
    assert sim.try_fill(order, bar3) is None


def test_stop_loss_sell_triggers_and_handles_gap_down():
    sim = OrderSimulator(CommissionModel(rate=0.0), SlippageModel(bps=10.0))
    stop_order = Order(order_id="1", symbol="AAPL", side=OrderSide.SELL, quantity=10, order_type=OrderType.STOP, stop_price=95.0)

    # Never hits stop
    assert sim.try_fill(stop_order, make_bar(100.0, 102.0, 96.0, 98.0)) is None

    # Intrabar stop hit -> fills at 95 * (1 - 0.001)
    fill = sim.try_fill(stop_order, make_bar(98.0, 99.0, 94.0, 94.5))
    assert fill is not None
    assert fill.fill_price == pytest.approx(95.0 * 0.999)

    # Gap down below stop -> fills at open * (1 - 0.001)
    gap_fill = sim.try_fill(stop_order, make_bar(90.0, 92.0, 89.0, 91.0))
    assert gap_fill is not None
    assert gap_fill.fill_price == pytest.approx(90.0 * 0.999)

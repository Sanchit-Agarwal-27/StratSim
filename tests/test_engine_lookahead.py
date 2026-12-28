from datetime import datetime, timedelta, timezone
import pytest

from quant_sandbox.data import load_bars_from_csv, save_bars_to_csv
from quant_sandbox.engine import BacktestEngine
from quant_sandbox.models import BacktestConfig, Bar
from quant_sandbox.strategy import Strategy, StrategyContext


def make_bars(prices: list[tuple[float, float, float, float]], symbol: str = "TEST") -> list[Bar]:
    base = datetime(2025, 1, 1, 9, 30, tzinfo=timezone.utc)
    return [
        Bar(
            timestamp=base + timedelta(days=i),
            symbol=symbol,
            open=o,
            high=h,
            low=l,
            close=c,
            volume=10_000.0,
        )
        for i, (o, h, l, c) in enumerate(prices)
    ]


class LookAheadProbeStrategy(Strategy):
    name = "Probe"

    def __init__(self) -> None:
        self.observed_lengths: list[int] = []

    def on_bar(self, ctx: StrategyContext, bar: Bar) -> None:
        hist = ctx.history()
        self.observed_lengths.append(len(hist))
        # Current bar must always be the last visible bar in history
        assert hist[-1] == bar
        # On bar 0, submit buy -> must execute on bar 1 open, NOT bar 0
        if len(hist) == 1:
            ctx.buy_market(bar.symbol, 10.0, tag="enter")
        # On bar 2, submit sell -> must execute on bar 3 open
        elif len(hist) == 3:
            ctx.close_position(bar.symbol, tag="exit")


def test_zero_lookahead_and_exact_manual_math():
    # Bar 0: close 100 (signal buy at bar 0 close)
    # Bar 1: open 102 -> fills buy 10 @ 102 (0 slippage, 0.1% comm = 1.02) -> cash = 10000 - 1021.02 = 8978.98
    # Bar 2: close 110 (signal sell at bar 2 close)
    # Bar 3: open 112 -> fills sell 10 @ 112 (0.1% comm = 1.12) -> cash = 8978.98 + 1120 - 1.12 = 10097.86
    bars = make_bars([
        (100, 101, 99, 100),
        (102, 105, 101, 104),
        (105, 111, 104, 110),
        (112, 113, 109, 111),
    ])
    config = BacktestConfig(initial_capital=10_000.0, commission_rate=0.001, slippage_bps=0.0)
    strategy = LookAheadProbeStrategy()
    result = BacktestEngine(config).run(strategy, bars)

    assert strategy.observed_lengths == [1, 2, 3, 4]
    assert len(result.fills) == 2
    assert result.fills[0].timestamp == bars[1].timestamp
    assert result.fills[0].fill_price == pytest.approx(102.0)
    assert result.fills[1].timestamp == bars[3].timestamp
    assert result.fills[1].fill_price == pytest.approx(112.0)

    assert len(result.trades) == 1
    trade = result.trades[0]
    assert trade.gross_pnl == pytest.approx(100.0)
    assert trade.commission_total == pytest.approx(2.14)
    assert trade.net_pnl == pytest.approx(97.86)
    assert result.metrics.final_equity == pytest.approx(10_097.86)


def test_engine_rejects_unsorted_bars():
    bars = make_bars([(100, 101, 99, 100), (101, 102, 100, 101)])
    reversed_bars = [bars[1], bars[0]]
    with pytest.raises(ValueError, match="chronologically"):
        BacktestEngine().run(LookAheadProbeStrategy(), reversed_bars)


def test_csv_roundtrip(tmp_path):
    bars = make_bars([(100, 105, 99, 103), (103, 106, 101, 105)], symbol="NVDA")
    csv_file = tmp_path / "nvda.csv"
    save_bars_to_csv(bars, csv_file)
    loaded = load_bars_from_csv(csv_file)
    assert len(loaded) == 2
    assert loaded[0].symbol == "NVDA"
    assert loaded[1].close == pytest.approx(105.0)

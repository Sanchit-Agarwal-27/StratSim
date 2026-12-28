"""Core event-driven backtesting engine."""

from __future__ import annotations

from typing import Sequence

from .execution import CommissionModel, OrderSimulator, SlippageModel
from .metrics import compute_metrics
from .models import BacktestConfig, BacktestResult, Bar, Order, OrderStatus
from .portfolio import Portfolio
from .strategy import Strategy, StrategyContext


class BacktestEngine:
    """Executes strategies bar-by-bar against historical OHLCV bars."""

    def __init__(self, config: BacktestConfig | None = None) -> None:
        self.config = config or BacktestConfig()

    def run(self, strategy: Strategy, bars: Sequence[Bar]) -> BacktestResult:
        """Run a backtest over chronologically ordered OHLCV bars."""
        if not bars:
            raise ValueError("Cannot run backtest on empty bars sequence")

        self._validate_chronological(bars)

        portfolio = Portfolio(self.config.initial_capital)
        simulator = OrderSimulator(
            commission_model=CommissionModel(
                rate=self.config.commission_rate,
                flat_fee=self.config.flat_commission,
            ),
            slippage_model=SlippageModel(bps=self.config.slippage_bps),
        )
        ctx = StrategyContext(all_bars=bars, portfolio=portfolio, config=self.config)
        rejected_orders: list[Order] = []

        strategy.on_start(ctx)

        for idx, bar in enumerate(bars):
            ctx._advance(idx, bar)

            # 1. Process orders submitted on prior bars against current bar prices.
            remaining_orders: list[Order] = []
            for order in list(ctx._pending_orders):
                if order.status != OrderStatus.PENDING:
                    continue

                fill = simulator.try_fill(order, bar)
                if fill is None:
                    remaining_orders.append(order)
                    continue

                ok, reason = portfolio.can_apply_fill(fill)
                if ok:
                    portfolio.apply_fill(fill)
                    order.status = OrderStatus.FILLED
                    strategy.on_fill(ctx, fill)
                else:
                    order.status = OrderStatus.REJECTED
                    order.rejection_reason = reason
                    rejected_orders.append(order)

            # Keep only orders that remained PENDING (respecting cancellations inside on_fill).
            ctx._pending_orders = [o for o in remaining_orders if o.status == OrderStatus.PENDING]

            # 2. Let strategy observe current bar and stage orders for future bars.
            strategy.on_bar(ctx, bar)
            ctx._flush_staged_orders()

            # 3. Record end-of-bar portfolio valuation.
            portfolio.record_equity(bar.timestamp, ctx._mark_prices)

        strategy.on_end(ctx)

        metrics = compute_metrics(
            initial_capital=self.config.initial_capital,
            equity_curve=portfolio.equity_curve,
            trades=portfolio.trades,
            total_commissions=portfolio.total_commissions,
            periods_per_year=self.config.periods_per_year,
        )

        return BacktestResult(
            strategy_name=strategy.name,
            symbol=bars[0].symbol,
            config=self.config,
            metrics=metrics,
            equity_curve=portfolio.equity_curve,
            trades=portfolio.trades,
            fills=portfolio.fills,
            rejected_orders=rejected_orders,
        )

    @staticmethod
    def _validate_chronological(bars: Sequence[Bar]) -> None:
        for i in range(1, len(bars)):
            if bars[i].timestamp < bars[i - 1].timestamp:
                raise ValueError(
                    f"Bars must be sorted chronologically: {bars[i].timestamp} < {bars[i - 1].timestamp} at index {i}"
                )

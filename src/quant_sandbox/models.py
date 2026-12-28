"""Core domain models for the event-driven backtesting engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional


class OrderSide(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(str, Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    STOP = "STOP"


class OrderStatus(str, Enum):
    PENDING = "PENDING"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"


@dataclass(frozen=True, slots=True)
class Bar:
    """Single OHLCV market bar."""

    timestamp: datetime
    symbol: str
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0

    def __post_init__(self) -> None:
        if self.open <= 0 or self.high <= 0 or self.low <= 0 or self.close <= 0:
            raise ValueError(f"Bar prices must be positive, got {self}")
        if self.high < max(self.open, self.close) or self.low > min(self.open, self.close):
            raise ValueError(f"Invalid OHLC relationship in bar: {self}")
        if self.volume < 0:
            raise ValueError(f"Bar volume cannot be negative, got {self.volume}")


@dataclass(slots=True)
class Order:
    """Represents a buy or sell order submitted by a strategy."""

    order_id: str
    symbol: str
    side: OrderSide
    quantity: float
    order_type: OrderType = OrderType.MARKET
    limit_price: Optional[float] = None
    stop_price: Optional[float] = None
    created_at: Optional[datetime] = None
    status: OrderStatus = OrderStatus.PENDING
    rejection_reason: Optional[str] = None
    tag: str = ""

    def __post_init__(self) -> None:
        if self.quantity <= 0:
            raise ValueError(f"Order quantity must be positive, got {self.quantity}")
        if self.order_type == OrderType.LIMIT and (self.limit_price is None or self.limit_price <= 0):
            raise ValueError("LIMIT order requires a positive limit_price")
        if self.order_type == OrderType.STOP and (self.stop_price is None or self.stop_price <= 0):
            raise ValueError("STOP order requires a positive stop_price")


@dataclass(frozen=True, slots=True)
class Fill:
    """Executed order fill event."""

    order_id: str
    symbol: str
    side: OrderSide
    quantity: float
    fill_price: float
    commission: float
    slippage_cost: float
    timestamp: datetime
    tag: str = ""


@dataclass(slots=True)
class Position:
    """Open long position tracked in the portfolio ledger."""

    symbol: str
    quantity: float
    avg_entry_price: float
    entry_time: datetime
    entry_commission: float = 0.0

    def market_value(self, price: float) -> float:
        return self.quantity * price

    def unrealized_pnl(self, price: float) -> float:
        return (price - self.avg_entry_price) * self.quantity


@dataclass(frozen=True, slots=True)
class Trade:
    """Closed round-trip trade record for analytics."""

    symbol: str
    quantity: float
    entry_time: datetime
    exit_time: datetime
    entry_price: float
    exit_price: float
    commission_total: float
    gross_pnl: float
    net_pnl: float
    return_pct: float
    entry_tag: str = ""
    exit_tag: str = ""


@dataclass(frozen=True, slots=True)
class EquityPoint:
    """Point-in-time portfolio valuation snapshot."""

    timestamp: datetime
    cash: float
    positions_value: float
    equity: float
    drawdown_pct: float = 0.0


@dataclass(frozen=True, slots=True)
class BacktestConfig:
    """Configuration for a backtest run."""

    initial_capital: float = 10_000.0
    commission_rate: float = 0.001   # 0.10% (10 bps) per side
    flat_commission: float = 0.0     # Optional fixed fee per order
    slippage_bps: float = 5.0        # 5 bps = 0.05% adverse fill slippage
    periods_per_year: int = 252      # Annualization factor (252 trading days)

    def __post_init__(self) -> None:
        if self.initial_capital <= 0:
            raise ValueError("initial_capital must be positive")
        if self.commission_rate < 0 or self.flat_commission < 0:
            raise ValueError("commission values cannot be negative")
        if self.slippage_bps < 0:
            raise ValueError("slippage_bps cannot be negative")
        if self.periods_per_year <= 0:
            raise ValueError("periods_per_year must be positive")


@dataclass(slots=True)
class PerformanceMetrics:
    """Summary KPIs computed from equity curve and closed trades."""

    initial_capital: float
    final_equity: float
    total_return_pct: float
    cagr_pct: float
    max_drawdown_pct: float
    sharpe_ratio: float
    sortino_ratio: float
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate_pct: float
    profit_factor: float
    avg_trade_pnl: float
    total_commissions: float


@dataclass(slots=True)
class BacktestResult:
    """Complete output of a backtest run."""

    strategy_name: str
    symbol: str
    config: BacktestConfig
    metrics: PerformanceMetrics
    equity_curve: list[EquityPoint] = field(default_factory=list)
    trades: list[Trade] = field(default_factory=list)
    fills: list[Fill] = field(default_factory=list)
    rejected_orders: list[Order] = field(default_factory=list)

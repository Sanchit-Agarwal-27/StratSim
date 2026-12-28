"""Quant Sandbox: Full Phases 1-5 Event-Driven Backtester, Robustness Engine, Marketplace & Automation."""

from .automation import AutomationManager
from .broker import AlpacaBrokerAdapter, BrokerAdapter, BrokerOrderResult, CredentialVault, PaperBrokerAdapter
from .data import generate_synthetic_bars, load_bars_from_csv, parse_bars_from_csv_text
from .engine import BacktestEngine
from .market_universe import CompanyDirectory, preload_company_bars
from .models import (
    BacktestConfig,
    BacktestResult,
    Bar,
    EquityPoint,
    Fill,
    Order,
    OrderSide,
    OrderStatus,
    OrderType,
    PerformanceMetrics,
    Position,
    Trade,
)
from .risk_guard import RiskCheckResult, RiskGuardrails
from .robustness import RobustnessReport, evaluate_robustness
from .schema import IndicatorSpec, RiskSpec, RuleCondition, RuleGroup, StrategySpec
from .schema_strategy import JsonRuleStrategy
from .strategy import Strategy, StrategyContext
from .templates import STARTER_TEMPLATES, get_starter_templates

__all__ = [
    "AlpacaBrokerAdapter",
    "AutomationManager",
    "BacktestConfig",
    "BacktestEngine",
    "BacktestResult",
    "Bar",
    "BrokerAdapter",
    "BrokerOrderResult",
    "CompanyDirectory",
    "CredentialVault",
    "EquityPoint",
    "Fill",
    "IndicatorSpec",
    "JsonRuleStrategy",
    "Order",
    "OrderSide",
    "OrderStatus",
    "OrderType",
    "PaperBrokerAdapter",
    "PerformanceMetrics",
    "Position",
    "RiskCheckResult",
    "RiskGuardrails",
    "RiskSpec",
    "RobustnessReport",
    "RuleCondition",
    "RuleGroup",
    "STARTER_TEMPLATES",
    "Strategy",
    "StrategyContext",
    "StrategySpec",
    "Trade",
    "evaluate_robustness",
    "generate_synthetic_bars",
    "get_starter_templates",
    "load_bars_from_csv",
    "parse_bars_from_csv_text",
    "preload_company_bars",
]

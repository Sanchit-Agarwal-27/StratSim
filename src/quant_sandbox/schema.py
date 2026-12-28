"""Declarative JSON Strategy Schema for Phase 2 no-code builder & strategy sharing."""

from __future__ import annotations

from typing import Literal, Optional, Union
from pydantic import BaseModel, Field, field_validator, model_validator

PRICE_FIELDS = {"price.close", "price.open", "price.high", "price.low", "close", "open", "high", "low"}

IndicatorType = Literal["SMA", "EMA", "RSI", "ROC"]
PriceSource = Literal["close", "open", "high", "low"]
ConditionOperator = Literal[">", "<", ">=", "<=", "crosses_above", "crosses_below"]
LogicOperator = Literal["AND", "OR"]
DifficultyLevel = Literal["Beginner", "Intermediate", "Advanced"]


class IndicatorSpec(BaseModel):
    """Technical indicator definition computed chronologically bar-by-bar."""

    id: str = Field(..., min_length=1, max_length=40, pattern=r"^[a-zA-Z][a-zA-Z0-9_]*$")
    type: IndicatorType
    period: int = Field(..., ge=1, le=500)
    source: PriceSource = "close"

    @model_validator(mode="after")
    def _validate_period_for_type(self) -> "IndicatorSpec":
        if self.type == "RSI" and self.period < 2:
            raise ValueError("RSI indicator requires period >= 2")
        return self


class RuleCondition(BaseModel):
    """Single boolean comparison or crossover condition."""

    left: str = Field(..., min_length=1)
    operator: ConditionOperator
    right: Union[str, float, int]


class RuleGroup(BaseModel):
    """Logical group of conditions combined with AND or OR."""

    logic: LogicOperator = "AND"
    conditions: list[RuleCondition] = Field(default_factory=list)


class RiskSpec(BaseModel):
    """Position sizing and protective exit rules."""

    allocation_pct: float = Field(default=0.95, gt=0.0, le=1.0)
    stop_loss_pct: Optional[float] = Field(default=0.05, gt=0.0, lt=1.0)
    take_profit_pct: Optional[float] = Field(default=None, gt=0.0, le=5.0)


class StrategySpec(BaseModel):
    """Full declarative JSON representation of a trading strategy."""

    id: Optional[str] = None
    name: str = Field(..., min_length=2, max_length=80)
    description: str = Field(default="", max_length=500)
    author: str = Field(default="Custom", max_length=60)
    difficulty: DifficultyLevel = "Beginner"
    indicators: list[IndicatorSpec] = Field(default_factory=list)
    entry_rules: RuleGroup
    exit_rules: RuleGroup = Field(default_factory=RuleGroup)
    risk: RiskSpec = Field(default_factory=RiskSpec)

    @field_validator("entry_rules")
    @classmethod
    def _require_entry_condition(cls, v: RuleGroup) -> RuleGroup:
        if not v.conditions:
            raise ValueError("entry_rules must contain at least one condition")
        return v

    @model_validator(mode="after")
    def _validate_references_and_exit(self) -> "StrategySpec":
        ids = [ind.id for ind in self.indicators]
        if len(ids) != len(set(ids)):
            raise ValueError("Indicator IDs must be unique")

        valid_refs = set(ids) | PRICE_FIELDS
        for group_name, group in (("entry_rules", self.entry_rules), ("exit_rules", self.exit_rules)):
            for cond in group.conditions:
                if cond.left not in valid_refs:
                    raise ValueError(f"{group_name}: unknown left reference '{cond.left}'")
                if isinstance(cond.right, str):
                    # Allow numeric strings to be treated as constants or require known refs
                    try:
                        float(cond.right)
                    except ValueError:
                        if cond.right not in valid_refs:
                            raise ValueError(f"{group_name}: unknown right reference '{cond.right}'")

        has_exit_rules = len(self.exit_rules.conditions) > 0
        has_risk_exit = self.risk.stop_loss_pct is not None or self.risk.take_profit_pct is not None
        if not has_exit_rules and not has_risk_exit:
            raise ValueError("Strategy must define at least one exit rule or a stop_loss_pct / take_profit_pct")

        return self

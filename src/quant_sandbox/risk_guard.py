"""Phase 5: Pre-Trade Risk Guardrails & Global Kill Switch."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .models import OrderSide


@dataclass(frozen=True, slots=True)
class RiskCheckResult:
    allowed: bool
    halt_bot: bool = False
    reason: Optional[str] = None


class RiskGuardrails:
    """Enforces hard daily loss, position size, order rate, and kill-switch protections."""

    def __init__(self) -> None:
        self.kill_switch_active: bool = False

    def activate_kill_switch(self) -> None:
        self.kill_switch_active = True

    def reset_kill_switch(self) -> None:
        self.kill_switch_active = False

    def check_pre_trade(
        self,
        bot: dict,
        side: OrderSide,
        order_notional: float,
        current_equity: float,
    ) -> RiskCheckResult:
        if self.kill_switch_active:
            return RiskCheckResult(
                allowed=False,
                halt_bot=True,
                reason="Global Emergency Kill Switch is active.",
            )

        if bot["status"] != "RUNNING":
            return RiskCheckResult(allowed=False, halt_bot=False, reason=f"Bot status is {bot['status']}.")

        # Daily max loss check
        start_eq = bot["initial_capital"]
        if start_eq > 0:
            loss_pct = ((start_eq - current_equity) / start_eq) * 100.0
            if loss_pct >= bot["max_daily_loss_pct"]:
                return RiskCheckResult(
                    allowed=False,
                    halt_bot=True,
                    reason=(
                        f"Daily max loss limit breached ({loss_pct:.2f}% >= {bot['max_daily_loss_pct']:.2f}%). "
                        "Bot auto-halted."
                    ),
                )

        if bot["orders_today"] >= bot["max_orders_per_day"]:
            return RiskCheckResult(
                allowed=False,
                halt_bot=True,
                reason=f"Max daily order limit reached ({bot['max_orders_per_day']}).",
            )

        if side == OrderSide.BUY and current_equity > 0:
            max_notional = current_equity * (bot["max_position_pct"] / 100.0)
            if order_notional > max_notional * 1.02:
                return RiskCheckResult(
                    allowed=False,
                    halt_bot=False,
                    reason=(
                        f"Order notional ${order_notional:.2f} exceeds max position cap "
                        f"(${max_notional:.2f} / {bot['max_position_pct']:.0f}%)."
                    ),
                )

        return RiskCheckResult(allowed=True)

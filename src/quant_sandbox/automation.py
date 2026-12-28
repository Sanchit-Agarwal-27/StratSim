"""Phase 5: Live Paper & Guarded Automated Trading Bot Manager."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import numpy as np

from .broker import AlpacaBrokerAdapter, BrokerAdapter, CredentialVault, PaperBrokerAdapter
from .models import Bar, OrderSide
from .risk_guard import RiskGuardrails
from .schema import StrategySpec
from .schema_strategy import _IncrementalIndicator
from .storage import Storage


class _BotRuntime:
    """In-memory indicator and bar state for a running automation bot."""

    def __init__(self, spec: StrategySpec) -> None:
        self.spec = spec
        self.indicators: dict[str, _IncrementalIndicator] = {
            ind.id: _IncrementalIndicator(ind) for ind in spec.indicators
        }
        self.prev_bar: Optional[Bar] = None


class AutomationManager:
    """Orchestrates automated strategy execution, paper accounts, and risk controls."""

    def __init__(
        self,
        storage: Storage,
        vault: Optional[CredentialVault] = None,
        paper_broker: Optional[BrokerAdapter] = None,
    ) -> None:
        self.storage = storage
        self.vault = vault or CredentialVault()
        self.paper_broker = paper_broker or PaperBrokerAdapter()
        self.risk_guard = RiskGuardrails()
        self._runtimes: dict[str, _BotRuntime] = {}
        self._rng = np.random.default_rng(101)

    def create_bot(
        self,
        name: str,
        symbol: str,
        spec: StrategySpec,
        mode: str = "paper",
        initial_capital: float = 10_000.0,
        max_daily_loss_pct: float = 5.0,
        max_position_pct: float = 95.0,
        max_orders_per_day: int = 20,
    ) -> dict[str, Any]:
        if mode not in ("paper", "live"):
            raise ValueError("Bot mode must be 'paper' or 'live'")
        if mode == "live" and not self.storage.list_credentials():
            raise ValueError("Cannot create live bot without saved broker credentials")

        bot = self.storage.create_bot(
            name=name,
            symbol=symbol,
            mode=mode,
            spec=spec,
            initial_capital=initial_capital,
            max_daily_loss_pct=max_daily_loss_pct,
            max_position_pct=max_position_pct,
            max_orders_per_day=max_orders_per_day,
        )
        self._runtimes[bot["bot_id"]] = _BotRuntime(spec)
        self.storage.add_bot_log(
            bot["bot_id"],
            "INFO",
            f"Bot '{name}' started in {mode.upper()} mode on {symbol.upper()} with ${initial_capital:,.2f}.",
        )
        return bot

    def save_broker_credentials(
        self,
        broker_name: str,
        api_key: str,
        api_secret: str,
        mode: str = "paper",
    ) -> dict[str, str]:
        cred_id = f"cred_{broker_name.lower()}_{mode.lower()}"
        encrypted = self.vault.encrypt_dict({"api_key": api_key, "api_secret": api_secret})
        self.storage.save_credential(cred_id, broker_name.lower(), mode.lower(), encrypted)
        return {"cred_id": cred_id, "broker_name": broker_name.lower(), "mode": mode.lower()}

    def pause_bot(self, bot_id: str) -> dict[str, Any]:
        bot = self.storage.update_bot_state(bot_id, status="PAUSED")
        if bot is None:
            raise ValueError("Bot not found")
        self.storage.add_bot_log(bot_id, "INFO", "Bot paused by user.")
        return bot

    def resume_bot(self, bot_id: str) -> dict[str, Any]:
        if self.risk_guard.kill_switch_active:
            raise ValueError("Cannot resume while Global Kill Switch is active. Reset Kill Switch first.")
        bot = self.storage.update_bot_state(bot_id, status="RUNNING", halt_reason=None)
        if bot is None:
            raise ValueError("Bot not found")
        self.storage.add_bot_log(bot_id, "INFO", "Bot resumed.")
        return bot

    def trigger_kill_switch(self) -> dict[str, Any]:
        self.risk_guard.activate_kill_switch()
        halted = 0
        for bot in self.storage.list_bots():
            if bot["status"] == "RUNNING":
                self.storage.update_bot_state(
                    bot["bot_id"],
                    status="HALTED",
                    halt_reason="Emergency Global Kill Switch triggered",
                )
                self.storage.add_bot_log(bot["bot_id"], "ALERT", "HALTED by Global Emergency Kill Switch.")
                halted += 1
        return {"kill_switch_active": True, "halted_bots": halted}

    def reset_kill_switch(self) -> dict[str, Any]:
        self.risk_guard.reset_kill_switch()
        return {"kill_switch_active": False}

    def step_bot_simulated_tick(self, bot_id: str, steps: int = 1) -> dict[str, Any]:
        """Generate simulated live market bars and step the bot through them."""
        bot = self.storage.get_bot(bot_id)
        if bot is None:
            raise ValueError("Bot not found")

        last_price = bot["last_price"] if bot["last_price"] > 0 else 100.0
        base_time = datetime.now(timezone.utc)
        latest = bot

        for i in range(max(1, min(steps, 200))):
            ret = float(self._rng.normal(0.0008, 0.016))
            open_p = round(last_price, 4)
            close_p = round(max(1.0, last_price * (1.0 + ret)), 4)
            high_p = round(max(open_p, close_p) * (1.0 + abs(float(self._rng.normal(0, 0.004)))), 4)
            low_p = round(max(0.5, min(open_p, close_p) * (1.0 - abs(float(self._rng.normal(0, 0.004))))), 4)
            bar = Bar(
                timestamp=base_time + timedelta(minutes=i + 1),
                symbol=bot["symbol"],
                open=open_p,
                high=high_p,
                low=low_p,
                close=close_p,
                volume=50_000.0,
            )
            latest = self.step_bot_with_bar(bot_id, bar)
            last_price = close_p
            if latest["status"] != "RUNNING":
                break
        return latest

    def step_bot_with_bar(self, bot_id: str, bar: Bar) -> dict[str, Any]:
        """Process a single live/incoming bar against the bot's strategy and risk guardrails."""
        bot = self.storage.get_bot(bot_id)
        if bot is None:
            raise ValueError("Bot not found")
        if bot["status"] != "RUNNING":
            return bot

        rt = self._runtimes.get(bot_id)
        if rt is None:
            rt = _BotRuntime(StrategySpec.model_validate(bot["spec"]))
            self._runtimes[bot_id] = rt

        for ind in rt.indicators.values():
            ind.update(bar)

        spec = rt.spec
        cash = float(bot["cash"])
        pos_qty = float(bot["position_qty"])
        avg_entry = float(bot["avg_entry_price"])
        realized_pnl = float(bot["realized_pnl"])
        orders_today = int(bot["orders_today"])
        bars_processed = int(bot["bars_processed"]) + 1
        signal = "HOLD"

        current_equity = cash + (pos_qty * bar.close)
        broker = self._resolve_broker(bot["mode"])

        # Check Stop-Loss / Take-Profit triggers first if holding a position
        exit_reason: Optional[str] = None
        if pos_qty > 1e-9 and avg_entry > 0:
            if spec.risk.stop_loss_pct is not None and bar.low <= avg_entry * (1.0 - spec.risk.stop_loss_pct):
                exit_reason = "stop_loss"
            elif spec.risk.take_profit_pct is not None and bar.high >= avg_entry * (1.0 + spec.risk.take_profit_pct):
                exit_reason = "take_profit"
            elif spec.exit_rules.conditions and self._eval_group(rt, spec.exit_rules, bar):
                exit_reason = "rule_exit"

        if pos_qty > 1e-9 and exit_reason is not None:
            notional = pos_qty * bar.close
            chk = self.risk_guard.check_pre_trade(bot, OrderSide.SELL, notional, current_equity)
            if not chk.allowed:
                return self._handle_risk_block(bot_id, bar.close, bars_processed, chk.halt_bot, chk.reason or "Blocked")

            res = broker.submit_market_order(bot["symbol"], OrderSide.SELL, pos_qty, bar.close)
            if res.accepted:
                proceeds = (res.filled_qty * res.fill_price) - res.commission
                trade_pnl = (res.fill_price - avg_entry) * res.filled_qty - res.commission
                cash += proceeds
                realized_pnl += trade_pnl
                pos_qty = 0.0
                avg_entry = 0.0
                orders_today += 1
                signal = f"SELL ({exit_reason})"
                self.storage.add_bot_log(
                    bot_id,
                    "TRADE",
                    f"{res.message} | Trigger: {exit_reason} | Realized PnL: ${trade_pnl:+.2f}",
                )
            else:
                self.storage.add_bot_log(bot_id, "ERROR", res.message)

        elif pos_qty <= 1e-9 and self._eval_group(rt, spec.entry_rules, bar):
            alloc = min(spec.risk.allocation_pct, bot["max_position_pct"] / 100.0)
            budget = cash * alloc
            qty = budget / (bar.close * 1.002)
            if qty > 1e-6:
                chk = self.risk_guard.check_pre_trade(bot, OrderSide.BUY, qty * bar.close, current_equity)
                if not chk.allowed:
                    return self._handle_risk_block(bot_id, bar.close, bars_processed, chk.halt_bot, chk.reason or "Blocked")

                res = broker.submit_market_order(bot["symbol"], OrderSide.BUY, qty, bar.close)
                if res.accepted:
                    cost = (res.filled_qty * res.fill_price) + res.commission
                    if cost <= cash + 1e-6:
                        cash = max(0.0, cash - cost)
                        pos_qty = res.filled_qty
                        avg_entry = res.fill_price
                        orders_today += 1
                        signal = "BUY (rule_entry)"
                        self.storage.add_bot_log(bot_id, "TRADE", res.message)
                else:
                    self.storage.add_bot_log(bot_id, "ERROR", res.message)

        rt.prev_bar = bar
        updated = self.storage.update_bot_state(
            bot_id,
            cash=cash,
            position_qty=pos_qty,
            avg_entry_price=avg_entry,
            realized_pnl=realized_pnl,
            orders_today=orders_today,
            last_price=bar.close,
            bars_processed=bars_processed,
            last_signal=signal,
        )
        assert updated is not None
        return updated

    def _handle_risk_block(
        self,
        bot_id: str,
        last_price: float,
        bars_processed: int,
        halt: bool,
        reason: str,
    ) -> dict[str, Any]:
        self.storage.add_bot_log(bot_id, "ALERT", f"Risk Guardrail: {reason}")
        updates: dict[str, Any] = {
            "last_price": last_price,
            "bars_processed": bars_processed,
            "last_signal": "RISK_BLOCKED",
        }
        if halt:
            updates["status"] = "HALTED"
            updates["halt_reason"] = reason
        updated = self.storage.update_bot_state(bot_id, **updates)
        assert updated is not None
        return updated

    def _resolve_broker(self, mode: str) -> BrokerAdapter:
        if mode == "paper":
            return self.paper_broker

        creds = [c for c in self.storage.list_credentials() if c["broker_name"] == "alpaca"]
        if not creds:
            return self.paper_broker
        enc = self.storage.get_credential_payload(creds[0]["cred_id"])
        assert enc is not None
        raw = self.vault.decrypt_dict(enc)
        return AlpacaBrokerAdapter(api_key=raw["api_key"], api_secret=raw["api_secret"], paper=False)

    @staticmethod
    def _eval_group(rt: _BotRuntime, group: Any, bar: Bar) -> bool:
        if not group.conditions:
            return False
        res = [AutomationManager._eval_cond(rt, c, bar) for c in group.conditions]
        return all(res) if group.logic == "AND" else any(res)

    @staticmethod
    def _eval_cond(rt: _BotRuntime, cond: Any, bar: Bar) -> bool:
        curr_l, prev_l = AutomationManager._resolve_op(rt, cond.left, bar)
        curr_r, prev_r = AutomationManager._resolve_op(rt, cond.right, bar)
        if curr_l is None or curr_r is None:
            return False
        op = cond.operator
        if op == ">":
            return curr_l > curr_r
        if op == "<":
            return curr_l < curr_r
        if op == ">=":
            return curr_l >= curr_r
        if op == "<=":
            return curr_l <= curr_r
        if op == "crosses_above":
            return prev_l is not None and prev_r is not None and prev_l <= prev_r and curr_l > curr_r
        if op == "crosses_below":
            return prev_l is not None and prev_r is not None and prev_l >= prev_r and curr_l < curr_r
        return False

    @staticmethod
    def _resolve_op(rt: _BotRuntime, ref: Any, bar: Bar) -> tuple[Optional[float], Optional[float]]:
        if isinstance(ref, (int, float)):
            v = float(ref)
            return v, v
        try:
            v = float(ref)
            return v, v
        except (TypeError, ValueError):
            pass
        field = ref.split(".", 1)[1] if isinstance(ref, str) and ref.startswith("price.") else ref
        if field in ("close", "open", "high", "low"):
            curr = float(getattr(bar, field))
            prev = float(getattr(rt.prev_bar, field)) if rt.prev_bar is not None else None
            return curr, prev
        ind = rt.indicators.get(ref)
        if ind is None:
            return None, None
        return ind.curr_value, ind.prev_value

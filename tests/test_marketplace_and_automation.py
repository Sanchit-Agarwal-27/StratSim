from datetime import datetime, timedelta, timezone
import pytest

from quant_sandbox.automation import AutomationManager
from quant_sandbox.broker import AlpacaBrokerAdapter, CredentialVault, PaperBrokerAdapter
from quant_sandbox.marketplace import seed_default_marketplace, verify_and_publish_strategy
from quant_sandbox.models import Bar, OrderSide
from quant_sandbox.schema import IndicatorSpec, RiskSpec, RuleCondition, RuleGroup, StrategySpec
from quant_sandbox.storage import Storage
from quant_sandbox.templates import STARTER_TEMPLATES


def test_marketplace_protected_listing_hides_rules_and_publishes_verified(tmp_path):
    storage = Storage(tmp_path / "mkt.db")
    try:
        seed_default_marketplace(storage)
        listings = storage.list_marketplace()
        assert len(listings) == 3

        protected = [x for x in listings if x["visibility"] == "protected"]
        assert len(protected) == 1
        assert protected[0]["spec"] is None
        assert protected[0]["verified_badge"] is True
        assert "health_score" in protected[0]["verified_metrics"]

        # Backend still retrieves spec for execution
        internal_spec = storage.get_listing_spec(protected[0]["listing_id"])
        assert internal_spec is not None

        pub = verify_and_publish_strategy(
            storage=storage,
            spec=STARTER_TEMPLATES[1],
            creator="JaneQuant",
            visibility="public",
        )
        assert pub["creator"] == "JaneQuant"
        assert pub["spec"] is not None
    finally:
        storage.close()


def test_credential_vault_and_alpaca_mock_transport(tmp_path):
    vault = CredentialVault(key_path=tmp_path / ".vault.key")
    token = vault.encrypt_dict({"api_key": "PK1234", "api_secret": "SEC9999"})
    assert "PK1234" not in token
    assert "SEC9999" not in token
    recovered = vault.decrypt_dict(token)
    assert recovered == {"api_key": "PK1234", "api_secret": "SEC9999"}

    captured = {}

    def fake_post(url, headers, payload):
        captured["url"] = url
        captured["headers"] = headers
        captured["payload"] = payload
        return {"id": "ALP-ORDER-1", "status": "filled", "filled_avg_price": "151.25"}

    adapter = AlpacaBrokerAdapter("PK1234", "SEC9999", paper=True, transport=fake_post)
    res = adapter.submit_market_order("AAPL", OrderSide.BUY, 5.0, 150.0)
    assert res.accepted is True
    assert res.order_id == "ALP-ORDER-1"
    assert res.fill_price == pytest.approx(151.25)
    assert captured["headers"]["APCA-API-KEY-ID"] == "PK1234"


def test_automation_bot_executes_trades_respects_daily_loss_and_kill_switch(tmp_path):
    storage = Storage(tmp_path / "auto.db")
    try:
        vault = CredentialVault(key_path=tmp_path / ".vault.key")
        mgr = AutomationManager(storage=storage, vault=vault, paper_broker=PaperBrokerAdapter(commission_rate=0.0, slippage_bps=0.0))

        # Simple always-buy when price > 0, stop-loss 5%, daily max loss 4%
        spec = StrategySpec(
            name="Simple Breakout",
            indicators=[],
            entry_rules=RuleGroup(conditions=[RuleCondition(left="price.close", operator=">", right=0)]),
            exit_rules=RuleGroup(conditions=[]),
            risk=RiskSpec(allocation_pct=0.90, stop_loss_pct=0.05),
        )
        bot = mgr.create_bot(
            name="TestBot",
            symbol="NVDA",
            spec=spec,
            mode="paper",
            initial_capital=10_000.0,
            max_daily_loss_pct=4.0,
            max_position_pct=95.0,
        )
        bid = bot["bot_id"]
        t0 = datetime(2025, 1, 1, 9, 30, tzinfo=timezone.utc)

        # Bar 1: enters long @ $100 (90 qty = $9000, cash = $1000)
        b1 = mgr.step_bot_with_bar(bid, Bar(t0, "NVDA", 100, 101, 99, 100, 1000))
        assert b1["position_qty"] == pytest.approx(89.820359, rel=1e-3)
        assert b1["last_signal"] == "BUY (rule_entry)"

        # Bar 2: crashes to $90 -> triggers stop_loss -> equity drops ~9% -> daily max loss 4% halts or exits
        b2 = mgr.step_bot_with_bar(bid, Bar(t0 + timedelta(minutes=1), "NVDA", 98, 99, 90, 90, 1000))
        assert b2["status"] == "HALTED"
        assert "Daily max loss" in (b2["halt_reason"] or "")

        # Launch a second bot and test Global Kill Switch
        bot2 = mgr.create_bot("Bot2", "AAPL", STARTER_TEMPLATES[0], mode="paper", initial_capital=5000.0)
        ks = mgr.trigger_kill_switch()
        assert ks["kill_switch_active"] is True
        assert ks["halted_bots"] == 1
        assert storage.get_bot(bot2["bot_id"])["status"] == "HALTED"

        with pytest.raises(ValueError, match="Kill Switch"):
            mgr.resume_bot(bot2["bot_id"])
    finally:
        storage.close()

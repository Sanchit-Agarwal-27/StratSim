"""Phase 5: Encrypted Credential Vault and Broker Execution Adapters."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from cryptography.fernet import Fernet

from .models import OrderSide


class CredentialVault:
    """Encrypts and decrypts broker API credentials at rest using Fernet (AES + HMAC)."""

    def __init__(self, key_path: str | Path = "data/.vault.key") -> None:
        env_key = os.environ.get("QUANT_VAULT_KEY")
        if env_key:
            self._fernet = Fernet(env_key.encode("utf-8"))
            return

        path = Path(key_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            key = path.read_bytes().strip()
        else:
            key = Fernet.generate_key()
            path.write_bytes(key)
        self._fernet = Fernet(key)

    def encrypt_dict(self, payload: dict[str, Any]) -> str:
        raw = json.dumps(payload).encode("utf-8")
        return self._fernet.encrypt(raw).decode("utf-8")

    def decrypt_dict(self, token: str) -> dict[str, Any]:
        raw = self._fernet.decrypt(token.encode("utf-8"))
        return json.loads(raw.decode("utf-8"))


@dataclass(frozen=True, slots=True)
class BrokerOrderResult:
    """Standardized execution response returned by any BrokerAdapter."""

    accepted: bool
    order_id: str
    fill_price: float
    filled_qty: float
    commission: float
    message: str


class BrokerAdapter(ABC):
    """Abstract interface for paper and live broker execution."""

    @abstractmethod
    def submit_market_order(
        self,
        symbol: str,
        side: OrderSide,
        quantity: float,
        reference_price: float,
    ) -> BrokerOrderResult:
        """Submit a market order and return fill/acceptance metadata."""


class PaperBrokerAdapter(BrokerAdapter):
    """Virtual live-paper execution adapter with realistic slippage and commission."""

    def __init__(self, commission_rate: float = 0.001, slippage_bps: float = 5.0) -> None:
        self.commission_rate = commission_rate
        self.slippage_bps = slippage_bps

    def submit_market_order(
        self,
        symbol: str,
        side: OrderSide,
        quantity: float,
        reference_price: float,
    ) -> BrokerOrderResult:
        slip = reference_price * (self.slippage_bps / 10_000.0)
        fill_price = reference_price + slip if side == OrderSide.BUY else max(1e-6, reference_price - slip)
        commission = quantity * fill_price * self.commission_rate
        return BrokerOrderResult(
            accepted=True,
            order_id=f"PPR-{uuid.uuid4().hex[:10]}",
            fill_price=fill_price,
            filled_qty=quantity,
            commission=commission,
            message=f"Paper {side.value} {quantity:.4f} {symbol} filled @ ${fill_price:.2f}",
        )


class AlpacaBrokerAdapter(BrokerAdapter):
    """REST adapter for Alpaca Markets (Paper or Live trading API)."""

    def __init__(
        self,
        api_key: str,
        api_secret: str,
        paper: bool = True,
        transport: Optional[Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]]] = None,
    ) -> None:
        self.api_key = api_key
        self.api_secret = api_secret
        self.base_url = "https://paper-api.alpaca.markets" if paper else "https://api.alpaca.markets"
        self._transport = transport or self._default_http_post

    def submit_market_order(
        self,
        symbol: str,
        side: OrderSide,
        quantity: float,
        reference_price: float,
    ) -> BrokerOrderResult:
        url = f"{self.base_url}/v2/orders"
        headers = {
            "APCA-API-KEY-ID": self.api_key,
            "APCA-API-SECRET-KEY": self.api_secret,
            "Content-Type": "application/json",
        }
        payload = {
            "symbol": symbol.upper(),
            "qty": str(round(quantity, 6)),
            "side": side.value.lower(),
            "type": "market",
            "time_in_force": "day",
        }
        try:
            resp = self._transport(url, headers, payload)
            filled_avg = float(resp.get("filled_avg_price") or reference_price)
            return BrokerOrderResult(
                accepted=True,
                order_id=str(resp.get("id", f"ALP-{uuid.uuid4().hex[:8]}")),
                fill_price=filled_avg,
                filled_qty=quantity,
                commission=0.0,
                message=f"Alpaca order submitted ({resp.get('status', 'accepted')})",
            )
        except Exception as exc:
            return BrokerOrderResult(
                accepted=False,
                order_id="",
                fill_price=0.0,
                filled_qty=0.0,
                commission=0.0,
                message=f"Alpaca order rejected: {exc}",
            )

    @staticmethod
    def _default_http_post(url: str, headers: dict[str, str], payload: dict[str, Any]) -> dict[str, Any]:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as res:
                return json.loads(res.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            body = err.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {err.code}: {body}") from err

"""FASE 5 — Adapter broker: DryRunSimulator (default) / MT5Demo / OANDA Practice.

KEAMANAN MUTLAK: semua adapter MENOLAK akun uang asli. USE_DEMO_ONLY=false
→ exception saat konstruksi. MT5 hanya tersedia di Windows (di Linux dilesakkan
dengan pesan jujur); OANDA butuh token practice milik pengguna.
"""
from __future__ import annotations

import os
import time
import uuid


def _demo_only_guard() -> None:
    if str(os.getenv("USE_DEMO_ONLY", "true")).strip().lower() not in ("true", "1", "yes"):
        raise RuntimeError(
            "DITOLAK: USE_DEMO_ONLY != true. Proyek ini WAJIB paper/demo. "
            "Akun uang asli tidak boleh disentuh (AGENTS.md §7)."
        )


class DryRunSimulator:
    """Simulator paper: mengisi order di harga yang diberikan + model biaya.
    Idempotent: satu posisi pada satu waktu; order_id unik per submit."""

    def __init__(self):
        _demo_only_guard()
        self.position = None  # {'id','side','lots','entry_px','sl','tp'}
        self.order_history = []
        self._last_bar_ts = None

    def submit_order(self, ts, side: int, lots: float, px: float, sl: float, tp: float):
        if self.position is not None:
            return None  # idempotency: tidak double-entry
        oid = uuid.uuid4().hex[:12]
        self.position = {"id": oid, "side": side, "lots": lots, "entry_px": px, "sl": sl, "tp": tp, "ts": ts}
        self.order_history.append(("OPEN", oid))
        return oid

    def close_position(self, ts, px: float, reason: str = ""):
        if self.position is None:
            return None
        p = self.position
        self.position = None
        self.order_history.append(("CLOSE", p["id"]))
        return {**p, "exit_px": px, "reason": reason, "exit_ts": ts}


class MT5DemoAdapter:
    """Demo MetaTrader 5 — HANYA Windows + terminal demo. Di Linux: gagal jujur."""

    def __init__(self):
        _demo_only_guard()
        if not all(os.getenv(k) for k in ("MT5_LOGIN", "MT5_PASSWORD", "MT5_SERVER")):
            raise RuntimeError("MT5DemoAdapter: MT5_LOGIN/PASSWORD/SERVER belum diisi di .env")
        try:
            import MetaTrader5 as mt5  # noqa: F401
        except Exception as e:
            raise RuntimeError(
                f"MetaTrader5 Python tidak tersedia di platform ini ({type(e).__name__}). "
                "MT5 = Windows-only; jalankan adapter ini di mesin Windows dgn terminal demo. "
                "Di sandbox/GitHub gunakan DryRunSimulator."
            ) from e
        raise NotImplementedError("Submit order demo MT5 belum diimplementasikan — fallback DryRunSimulator.")

    def submit_order(self, *a, **k):
        raise NotImplementedError

    def close_position(self, *a, **k):
        raise NotImplementedError


class OandaPracticeAdapter:
    """OANDA fxTrade PRACTICE — butuh token practice milik pengguna (tidak keyless)."""

    PRACTICE_HOST = "https://api-fxpractice.oanda.com"

    def __init__(self):
        _demo_only_guard()
        if str(os.getenv("OANDA_ENV", "practice")).lower() != "practice":
            raise RuntimeError("DITOLAK: OANDA_ENV != 'practice'. Hanya practice/demo.")
        if not all(os.getenv(k) for k in ("OANDA_ACCOUNT_ID", "OANDA_ACCESS_TOKEN")):
            raise RuntimeError("OandaPracticeAdapter: OANDA_ACCOUNT_ID/ACCESS_TOKEN belum diisi di .env")
        self.account_id = os.getenv("OANDA_ACCOUNT_ID")
        self.token = os.getenv("OANDA_ACCESS_TOKEN")

    def submit_order(self, ts, side: int, lots: float, px: float, sl: float, tp: float):
        import requests

        units = int(round(lots * 100)) * side  # 1 lot XAU = 100 oz (XAU_USD)
        body = {
            "order": {
                "type": "MARKET",
                "instrument": "XAU_USD",
                "units": str(units),
                "timeInForce": "FOK",
                "positionFill": "DEFAULT",
                "stopLossOnFill": {"price": f"{sl:.3f}"},
                "takeProfitOnFill": {"price": f"{tp:.3f}"} if tp else None,
            }
        }
        body["order"] = {k: v for k, v in body["order"].items() if v is not None}
        r = requests.post(
            f"{self.PRACTICE_HOST}/v3/accounts/{self.account_id}/orders",
            json=body, headers={"Authorization": f"Bearer {self.token}"},
            timeout=20,
        )
        r.raise_for_status()
        return r.json().get("orderCreateTransaction", {}).get("id")

    def close_position(self, ts, px: float = 0.0, reason: str = ""):
        import requests

        side = "long" if (self.position_side() > 0) else "short"
        r = requests.put(
            f"{self.PRACTICE_HOST}/v3/accounts/{self.account_id}/positions/XAU_USD/close",
            json={f"{side}Units": "ALL"},
            headers={"Authorization": f"Bearer {self.token}"},
            timeout=20,
        )
        r.raise_for_status()
        return r.json()

    def position_side(self) -> int:
        import requests

        r = requests.get(
            f"{self.PRACTICE_HOST}/v3/accounts/{self.account_id}/positions/XAU_USD",
            headers={"Authorization": f"Bearer {self.token}"}, timeout=20,
        )
        r.raise_for_status()
        position = r.json()["position"]
        long_units = float(position["long"]["units"])
        short_units = float(position["short"]["units"])
        if long_units > 0 and short_units == 0:
            return 1
        if short_units < 0 and long_units == 0:
            return -1
        raise RuntimeError("Posisi XAU_USD kosong atau dua arah; penutupan otomatis ditolak")

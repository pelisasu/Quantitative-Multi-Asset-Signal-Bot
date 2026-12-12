"""signal_higiene.py — Dedup, cooldown, cek volatilitas/spread, format alert.

Skema sinyal sesuai AGENTS.MD Bagian 1.4 (lengkap, tidak boleh ada kolom hilang).
Penyimpanan status: JSON file (pipeline riset ini mandiri; produksi Telegram
tetap memakai SQLite WAL di bot.py).
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Dict, List, Optional

import pandas as pd

REQUIRED_FIELDS = (
    "timestamp", "symbol", "timeframe", "regime", "style", "direction",
    "entry_ref", "stop_loss", "take_profit_1", "take_profit_2", "atr", "signal_id",
)
OPTIONAL_FIELDS = ("meta_probability", "macro_aligned", "setup", "reason")


def _cfg(section: str, key: str) -> float:
    from config import get
    return get(section, key)


def make_signal_id(symbol: str, timeframe: str, bar_ts: str, direction: str) -> str:
    """Idempotensi: sha1(symbol|timeframe|bar_ts|direction)[:16] — selaras bot.py."""
    raw = f"{symbol}|{timeframe}|{bar_ts}|{direction}"
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def build_signal(df: pd.DataFrame, idx: int, sig: Dict[str, Any], symbol: str = "XAUUSD",
                 timeframe: str = "H1", meta_probability: Optional[float] = None,
                 source_name: str = "unknown", calibration_offset: float = 0.0) -> Dict[str, Any]:
    """Bungkus sinyal primer menjadi paket lengkap + signal_id + timestamp.

    v4.8.0: skema wajib bertambah `source_name` & `calibration_offset`
    (AGENTS.MD Bagian 2.3 — transparansi sumber & kalibrasi di tiap sinyal).
    """
    bar_ts = pd.Timestamp(df["timestamp"].iloc[idx]).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = {
        "timestamp": bar_ts,
        "symbol": symbol,
        "timeframe": timeframe,
        "regime": sig["regime"],
        "style": sig["style"],
        "direction": sig["direction"],
        "entry_ref": sig["entry_ref"],
        "stop_loss": sig["stop_loss"],
        "take_profit_1": sig["take_profit_1"],
        "take_profit_2": sig["take_profit_2"],
        "atr": sig["atr"],
        "signal_id": make_signal_id(symbol, timeframe, bar_ts, sig["direction"]),
        "bar_index": int(idx),
        "source_name": source_name,
        "calibration_offset": float(calibration_offset),
        "setup": sig.get("setup", ""),
        "reason": sig.get("reason", ""),
    }
    if meta_probability is not None:
        out["meta_probability"] = round(float(meta_probability), 4)
    return out


def validate_price_order(sig: Dict[str, Any]) -> bool:
    """BUY: SL<Entry<TP1<TP2. SELL: SL>Entry>TP1>TP2. Melanggar = sinyal invalid."""
    e, sl, t1, t2 = (sig["entry_ref"], sig["stop_loss"],
                     sig["take_profit_1"], sig["take_profit_2"])
    if sig["direction"] == "BUY":
        return sl < e < t1 < t2
    if sig["direction"] == "SELL":
        return sl > e > t1 > t2
    return False


def check_environment(df: pd.DataFrame, idx: int, spread: Optional[float] = None) -> Dict[str, Any]:
    """Cek volatilitas ekstrem & spread tidak wajar (hanya data <= idx)."""
    row = df.iloc[idx]
    reasons = []
    atr_z = row["atr_z"] if "atr_z" in df.columns else None
    if atr_z is not None and pd.notna(atr_z) and \
            float(atr_z) >= float(_cfg("hygiene", "atr_spike_z")):
        reasons.append(f"atr_z={float(atr_z):.2f} ekstrem")
    if spread is not None and \
            float(spread) > float(_cfg("regime", "base_spread_xau")) * \
            float(_cfg("hygiene", "spread_cap_ratio")):
        reasons.append(f"spread={spread:.2f} tidak wajar")
    return {"ok": not reasons, "reasons": reasons}


def _cfg_all(section: str) -> Dict[str, float]:
    from config import CONFIG
    return CONFIG[section]


class SignalStore:
    """Status sinyal: dedup by signal_id + cooldown per (symbol, direction)."""

    def __init__(self, path: str):
        self.path = path
        self._state: Dict[str, Any] = {"signals": [], "last_bar_index": {}}
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                self._state = json.load(f)

    # -- dedup -------------------------------------------------------------
    def is_duplicate(self, signal_id: str) -> bool:
        return any(s["signal_id"] == signal_id for s in self._state["signals"])

    # -- cooldown ------------------------------------------------------------
    def cooldown_ok(self, symbol: str, direction: str, bar_index: int) -> bool:
        key = f"{symbol}|{direction}"
        last = self._state["last_bar_index"].get(key)
        if last is None:
            return True
        return (bar_index - int(last)) >= int(_cfg("hygiene", "cooldown_bars"))

    # -- penerimaan ----------------------------------------------------------
    def accept(self, sig: Dict[str, Any]) -> Dict[str, Any]:
        """Kembalikan dict {accepted, reason}; sinyal valid disimpan permanen."""
        for f in REQUIRED_FIELDS:
            if f not in sig:
                return {"accepted": False, "reason": f"kolom wajib hilang: {f}"}
        if not validate_price_order(sig):
            return {"accepted": False, "reason": "urutan harga invalid (SL/Entry/TP)"}
        if self.is_duplicate(sig["signal_id"]):
            return {"accepted": False, "reason": "duplikat signal_id (anti-spam)"}
        if not self.cooldown_ok(sig["symbol"], sig["direction"], sig["bar_index"]):
            return {"accepted": False,
                    "reason": f"cooldown {int(_cfg('hygiene', 'cooldown_bars'))} bar belum lewat"}
        self._state["signals"].append(sig)
        key = f"{sig['symbol']}|{sig['direction']}"
        self._state["last_bar_index"][key] = sig["bar_index"]
        self._save()
        return {"accepted": True, "reason": "ok"}

    def _save(self) -> None:
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self._state, f, indent=1)
        os.replace(tmp, self.path)  # atomic — tidak ada state setengah jalan


def format_alert(sig: Dict[str, Any]) -> str:
    """Format pesan alert siap Telegram (tanpa janji profit; angka terukur)."""
    arrow = "\U0001F7E2" if sig["direction"] == "BUY" else "\U0001F534"
    meta = f" | meta_p={sig['meta_probability']:.2f}" if "meta_probability" in sig else ""
    src = f"Sumber: {sig.get('source_name', 'n/a')} (offset {sig.get('calibration_offset', 0.0):+.2f})\n"
    return (
        f"{arrow} {sig['symbol']} {sig['timeframe']} — {sig['direction']}\n"
        f"Rezim: {sig['regime']} | Gaya: {sig['style']}{meta}\n"
        f"Bar close: {sig['timestamp']} (UTC)\n"
        f"{src}"
        f"Entry : {sig['entry_ref']}\n"
        f"SL    : {sig['stop_loss']}\n"
        f"TP1   : {sig['take_profit_1']}\n"
        f"TP2   : {sig['take_profit_2']}\n"
        f"ATR   : {sig['atr']}\n"
        f"signal_id: {sig['signal_id']}\n"
        f"Eksekusi <=15 mnt; skip bila harga geser >30% jarak SL; tanpa SL = tidak trade."
    )

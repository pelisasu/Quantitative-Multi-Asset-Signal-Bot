"""v4.9.8 — adopsi terukur ide rekayasa dari mesin "v5.0.0-XAU" (audit ketujuh).

DIADOPSI (rekayasa, tanpa sentuh rem risiko):
  1. Host circuit breaker: host 403/451 diistirahatkan 30 menit sepanjang run.
  2. data-api.binance.vision diurutkan PERTAMA (runner US pasti gagal di api.binance.com).
  3. Anti-spam Telegram: error identik dalam 60 menit tak dikirim ulang.
DITOLAK (rem risiko = hak pemilik): overshoot 2.50, hard cap 2.00%/trade,
weekly lock 4.5%, risk_pct_intraday 0.65%.
"""
import sys
import time
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bot  # noqa: E402


def _ver(v: str):
    # v4.9.12: versi dibandingkan numerik (leksikal rusak sejak v4.9.10)
    # v4.9.16: versi ber-suffix ("v4.9.16-XAU-NAS") — ambil bagian numerik saja
    return tuple(int(x) for x in v.lstrip("v").split("-")[0].split("."))


BOT_SRC = Path(bot.__file__).read_text()


class _Resp:
    def __init__(self, status=200, ok=None):
        self.status_code = status
        self._ok = (200 <= status < 300) if ok is None else ok

    @property
    def ok(self):
        return self._ok

    def json(self):
        return {}

    def raise_for_status(self):
        if not self.ok:
            raise RuntimeError(f"HTTP {self.status_code}")


def setup_function():
    bot._HOST_BLOCKED_UNTIL.clear()
    bot._ERROR_NOTIF_TS.update({"msg": "", "ts": 0.0})


def teardown_function():
    bot._HOST_BLOCKED_UNTIL.clear()


# ---------------- 1: host circuit breaker ----------------
def test_451_blocks_host_for_30_minutes():
    calls = []

    def fake_get(url, **kw):
        calls.append(url)
        return _Resp(451)

    with mock.patch.object(bot.requests, "get", side_effect=fake_get):
        r1 = bot._http_get("https://api.example.com/v1/data")
        r2 = bot._http_get("https://api.example.com/v1/data")
    assert r1 is None and r2 is None
    assert len(calls) == 1, "host yang 451 tidak boleh dihantam ulang"
    assert bot._HOST_BLOCKED_UNTIL["api.example.com"] > time.time() + 1700


def test_403_blocks_host_too():
    with mock.patch.object(bot.requests, "get", return_value=_Resp(403)):
        assert bot._http_get("https://x.example.com/a") is None
    assert "x.example.com" in bot._HOST_BLOCKED_UNTIL


def test_429_does_not_block_caller_handles_it():
    calls = []

    def fake_get(url, **kw):
        calls.append(url)
        return _Resp(429)

    with mock.patch.object(bot.requests, "get", side_effect=fake_get):
        r = bot._http_get("https://q.example.com/a")
        r2 = bot._http_get("https://q.example.com/a")
    assert r is not None and r2 is not None, "429 = keputusan pemanggil (backoff/Retry-After)"
    assert "q.example.com" not in bot._HOST_BLOCKED_UNTIL


def test_200_passes_through():
    with mock.patch.object(bot.requests, "get", return_value=_Resp(200)):
        r = bot._http_get("https://ok.example.com/a")
    assert r is not None and r.ok


def test_network_error_returns_none_no_block():
    with mock.patch.object(bot.requests, "get", side_effect=OSError("net down")):
        assert bot._http_get("https://down.example.com/a") is None
    assert "down.example.com" not in bot._HOST_BLOCKED_UNTIL, "error jaringan biasa != blokir"


def test_all_data_hosts_routed_through_circuit_breaker():
    # seluruh pemanggilan data HTTP memakai _http_get (requests.get hanya di dalamnya)
    assert BOT_SRC.count("requests.get(") == 1
    assert BOT_SRC.count("_http_get(") > 10


# ---------------- 2: vision first ----------------
def test_binance_hosts_vision_first():
    assert bot._BINANCE_HOSTS[0] == "https://data-api.binance.vision"


# ---------------- 3: anti-spam error Telegram ----------------
def test_error_dedup_same_message_60_minutes():
    assert bot._should_notify_error("KeyError: 'X'") is True
    assert bot._should_notify_error("KeyError: 'X'") is False
    time.sleep(0.01)
    bot._ERROR_NOTIF_TS["ts"] -= 3700.0  # simulasikan 60+ menit lewat
    assert bot._should_notify_error("KeyError: 'X'") is True


def test_error_dedup_different_message_sends():
    assert bot._should_notify_error("err A") is True
    assert bot._should_notify_error("err B") is True


# ---------------- rem risiko pemilik tetap utuh ----------------
def test_owner_risk_envelope_untouched_by_adoption():
    assert bot.ACCOUNT["max_risk_overshoot"] == 1.50
    assert bot.ACCOUNT["risk_pct_swing"] == 0.75
    assert bot.ACCOUNT["risk_pct_scalp"] == 0.50
    assert bot.WEEKLY_DD_LOCK_PCT == 3.0
    assert "max_hard_risk_pct" not in bot.ACCOUNT  # hard cap 2% v5.0.0 DITOLAK


def test_version_v498():
    assert _ver(bot.BOT_VERSION) >= (4, 9, 8)

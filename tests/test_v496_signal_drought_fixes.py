"""v4.9.6 — tindak lanjut analisa "kenapa belum ada sinyal" (audit kelima).

Verifikasi pertama: data state bot sendiri (reject_counts) MEMBANTAH klaim
"penyebab paling besar = lot-floor": risk=0 — sinyal belum pernah ditolak
calc_lot. Penyebab aktual: scalping_off=552, disabled=209 (SWING gagal WF),
score=68, choppy=67.

Dua perbaikan diterapkan (keduanya terverifikasi di kode):
  A. sl_ref tidak lagi melebarkan SL live hingga 1.30x — SL kembali ATR murni
     100% paritas dgn backtest (sl_ref tetap tampil di Telegram sbg informasi).
  B. Di floor min-lot, tier_mult 0.85 tidak lagi membunuh sinyal: uji tolak
     memakai budget DASAR — envelope keras 1.5x budget dasar TIDAK berubah
     (identik dgn hak Tier A+; risiko per trade tetap <= ~1.13%).
Yang DITOLAK: kenaikan risiko dasar ke 1.00% (keputusan pemilik: 0.5%/0.75%).
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bot  # noqa: E402

BOT_SRC = Path(bot.__file__).read_text()
CONTRACT = bot.INSTRUMENTS["XAUUSD"]["contract"]
BAL = 1853.10


# ---------------- A: sl_ref display-only ----------------
def test_sl_ref_no_longer_widens_live_sl():
    assert "sl = float(sl_ref)" not in BOT_SRC
    assert "pelebaran SL via sl_ref DIHAPUS" in BOT_SRC
    # sl_ref masih dihitung & ditampilkan (informasi struktur, bukan eksekusi)
    assert '"sl_ref": sl_ref' in BOT_SRC


# ---------------- B: tier_mult tidak membunuh sinyal di floor min-lot ----------------
def test_calc_lot_math_tiered_vs_base():
    """SL $18 pada XAUUSD: Tier A (0.6375%) DITOLAK, budget dasar (0.75%) LOLOS."""
    tiered_pct = 0.75 * 0.85          # 0.6375% -> budget $11.81
    base_pct = 0.75                    # -> budget $13.90
    lot_t, risk_t, _, rej_t = bot.calc_lot(BAL, tiered_pct, 18.0, CONTRACT)
    lot_b, risk_b, _, rej_b = bot.calc_lot(BAL, base_pct, 18.0, CONTRACT)
    assert lot_t == 0.01 and lot_b == 0.01            # keduanya floored ke min-lot
    assert abs(risk_t - 18.0) < 0.01                   # risiko aktual = $18
    assert rej_t is True                               # $18 > $11.81*1.5 = $17.72
    assert rej_b is False                              # $18 <= $13.90*1.5 = $20.85


def test_calc_lot_base_cap_still_hard():
    """Rem keras TIDAK berubah: SL $25 -> $25 > $20.85 -> TETAP DITOLAK."""
    _, risk, _, rej = bot.calc_lot(BAL, 0.75, 25.0, CONTRACT)
    assert abs(risk - 25.0) < 0.01 and rej is True


def test_evaluate_reject_uses_base_budget_retry():
    assert "base_risk_pct * float(GLOBAL.get(\"live_risk_scale\", 1.0))" in BOT_SRC
    assert "min_lot risk overshoot" in BOT_SRC
    # panggilan calc_lot kedua (uji ulang budget dasar) ada sebelum penolakan final
    body = BOT_SRC[BOT_SRC.index("base_risk_pct = (ACCOUNT"):]
    body = body[: body.index("note_reject(\"risk\")")]
    assert body.count("calc_lot(") == 2


# ---------------- risiko dasar TIDAK dinaikkan (keputusan pemilik) ----------------
def test_base_risk_unchanged():
    assert bot.ACCOUNT["risk_pct_swing"] == 0.75
    assert bot.ACCOUNT["risk_pct_scalp"] == 0.50
    assert bot.ACCOUNT["max_risk_overshoot"] == 1.50


# ---------------- fakta "kenapa belum ada sinyal" terdokumentasi ----------------
def test_scalping_flag_default_off():
    assert bot.ENABLE_SCALPING is False  # scalping_off=552 di reject_counts


def test_version_v496():
    assert bot.BOT_VERSION == "v4.9.6"

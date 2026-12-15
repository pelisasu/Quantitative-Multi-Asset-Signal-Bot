"""v4.9.14 (R-18 / RN-019): demosi gerbang makro DXY & DFII10 jadi informasional.

Keputusan pemilik (disetujui "1,2,3"): Bukti R-17 (RN-017) menunjukkan DXY dan
DFII10 melakukan 0 veto pada replay WF 5 tahun — gerbang tidak pernah aktif
secara historis, sehingga membiarkannya hard-veto di live hanya memotong
paritas live-vs-backtest tanpa bukti manfaat. Gerbang 5-lapis TETAP hard-veto.

Juga: uji presisi calc_lot untuk solusi cent-account (keputusan 3) —
matematika contoh yang disetujui pemilik: saldo $1,853.10, risiko 0.75%,
SL $28, pip-value cent = 1.0 -> lot 0.49, risiko riil $13.72 (0.74%).
"""

import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bot  # noqa: E402

_BOT_DIR = str(Path(__file__).resolve().parents[1])


def _bot_source() -> str:
    with open(os.path.join(_BOT_DIR, "bot.py"), "r", encoding="utf-8") as f:
        return f.read()


class TestDemoteMacroGates(unittest.TestCase):
    def test_default_flags_are_informational(self):
        """Default DEMOTED (pemilik menyetujui demosi): tidak memblokir."""
        self.assertFalse(bot.DXY_VETO)
        self.assertFalse(bot.DFII10_VETO)

    def test_env_kill_switch_restores_hard_veto(self):
        """Kill-switch env memulihkan hard-veto tanpa ubah kode."""
        for env_name, attr in (("BOT_DXY_VETO", "DXY_VETO"), ("BOT_DFII10_VETO", "DFII10_VETO")):
            env = dict(os.environ)
            env[env_name] = "1"
            env.setdefault("BOT_DB_PATH", os.path.join(_BOT_DIR, "trading_signals_v4_2.db"))
            code = (
                "import bot;"
                f"print(int(bot.{attr}))"
            )
            out = subprocess.run(
                [sys.executable, "-c", code],
                capture_output=True,
                text=True,
                cwd=_BOT_DIR,
                env=env,
                timeout=180,
            )
            self.assertEqual(out.returncode, 0, out.stderr[-500:])
            self.assertIn("1", out.stdout.strip())

    def test_dxy_hard_veto_is_gated_by_flag(self):
        """Hard-return DXY hanya boleh berada di dalam cabang `if DXY_VETO:`."""
        src = _bot_source()
        dxy_block = src[src.index("dxy_macro = _dxy_intraday_impulse()") : src.index("ry = _fred_last")]
        self.assertIn("if DXY_VETO:", dxy_block)
        self.assertIn("informasional (R-17/RN-019), tidak memblokir", dxy_block)
        self.assertIn('note_reject("macro")', dxy_block)

    def test_dfii10_hard_veto_is_gated_by_flag(self):
        """Hard-return DFII10 hanya boleh berada di dalam cabang `if DFII10_VETO:`."""
        src = _bot_source()
        df_block = src[src.index('ry = _fred_last("DFII10", obs_lookback=6)') : src.index("xau_5layer = analyze_xau_5layer_df")]
        self.assertIn("if DFII10_VETO:", df_block)
        self.assertIn("informasional (R-17/RN-019), tidak memblokir", df_block)
        self.assertIn('note_reject("macro")', df_block)

    def test_five_layer_gate_remains_hard_veto(self):
        """Gerbang 5-lapis TETAP hard-veto (satu-satunya dgn bukti R-17)."""
        src = _bot_source()
        five_layer_block = src[
            src.index("xau_5layer = analyze_xau_5layer_df(df_htf") : src.index("# v4.9.6 (audit #5 A / R-9a)")
        ]
        self.assertIn('note_reject("choppy")', five_layer_block)
        self.assertIn("return None", five_layer_block)
        # Demosi TIDAK boleh menyentuh gerbang 5-lapis
        self.assertNotIn("if DXY_VETO:", five_layer_block)


class TestCalcLotCentAccount(unittest.TestCase):
    """Keputusan 3 (RN-019): solusi lot-floor XAUUSD pada harga emas tinggi.

    Akun Standard ($1,853.10, pip_value=100): SL $28 -> risiko $28 pada lot
    minimum 0.01 -> melewati batas overshoot 1.5x ($20.85) -> DITOLAK.
    Akun Cent (pip_value=1.0 dalam USD): lot 0.49, risiko riil $13.72 (0.74%)
    -> DITERIMA dgn presisi. Tidak ada perubahan logika calc_lot —
    tes ini mengunci bukti matematisnya.
    """

    CENT_CONTRACT = {
        "pip_value_per_lot": 1.0,
        "min_lot": 0.01,
        "max_lot": 5.0,
        "lot_step": 0.01,
        "decimals": 2,
    }
    STANDARD_CONTRACT = {
        "pip_value_per_lot": 100.0,
        "min_lot": 0.01,
        "max_lot": 5.0,
        "lot_step": 0.01,
        "decimals": 2,
    }

    def test_cent_account_precise_sizing_usd_normalized(self):
        """Contoh disetujui pemilik: $1,853.10, 0.75%, SL $28, pip 1.0 (USD).

        risk_amt = $13.90; raw = 13.898/28 = 0.4964 -> floor ke step 0.01
        -> lot 0.49; risiko riil 0.49*28 = $13.72 = 0.7404% (diterima).
        """
        lot, risk, warn, reject = bot.calc_lot(
            1853.10, 0.75, 28.0, self.CENT_CONTRACT
        )
        self.assertEqual(lot, 0.49)
        self.assertEqual(risk, 13.72)
        self.assertFalse(warn)
        self.assertFalse(reject)

    def test_cent_account_equivalent_mt5_native_cents(self):
        """Varian MT5-native: BOT_BALANCE=185310 (USc) + XAU_PIP_VALUE=100.

        Identik: lot 0.49 cent-lot, risiko 1372 USc = $13.72.
        """
        contract = dict(self.CENT_CONTRACT)
        contract["pip_value_per_lot"] = 100.0
        lot, risk, warn, reject = bot.calc_lot(
            185310.0, 0.75, 28.0, contract
        )
        self.assertEqual(lot, 0.49)
        self.assertEqual(risk, 1372.0)  # USc
        self.assertFalse(reject)

    def test_standard_account_sl28_rejected_by_overshoot(self):
        """Akun Standard: SL $28 pada 0.01 lot = risiko $28 > batas $20.85."""
        lot, risk, warn, reject = bot.calc_lot(
            1853.10, 0.75, 28.0, self.STANDARD_CONTRACT
        )
        self.assertEqual(lot, 0.01)
        self.assertEqual(risk, 28.0)
        self.assertTrue(reject)

    def test_standard_account_boundary_sl20_allowed(self):
        """Batas tepat: SL $20 -> risiko $20 <= $20.85 (1.5x) -> diterima
        (warn menyala karena >1.25x budget, tapi tidak ditolak)."""
        lot, risk, warn, reject = bot.calc_lot(
            1853.10, 0.75, 20.0, self.STANDARD_CONTRACT
        )
        self.assertEqual(lot, 0.01)
        self.assertEqual(risk, 20.0)
        self.assertTrue(warn)
        self.assertFalse(reject)

    def test_cent_account_narrow_sl_also_precise(self):
        """SL sempit di cent ($12): raw = 13.898/12 = 1.158 -> lot 1.15,
        risiko riil $13.80 = 0.7447% — tetap presisi di kedua arah lebar SL."""
        lot, risk, warn, reject = bot.calc_lot(
            1853.10, 0.75, 12.0, self.CENT_CONTRACT
        )
        self.assertEqual(lot, 1.15)
        self.assertEqual(risk, 13.80)
        self.assertFalse(warn)
        self.assertFalse(reject)


if __name__ == "__main__":
    unittest.main()

"""FUND-1 (v1) — guard test bot rezim fundamental KEYLESS.

Kontrak yang dijaga:
- 100% keyless: tidak ada TwelveData/Gemini/MetaApi/deepseek di source.
- Jujur: label "bukan sinyal trading" + arah ke sinyal resmi bot utama.
- Anti-whipsaw: flip butuh PERSISTENCE_DAYS hari berturut-turut.
- Z-score point-in-time (shift(1)) — anti look-ahead.
- Workflow: cron sendiri, concurrency grup sendiri, persist tahan-balapan (rm -f).
"""
import os
import re
import subprocess
import sys

import numpy as np
import pandas as pd
import yaml

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src() -> str:
    with open(os.path.join(REPO, "fund1_bot.py"), encoding="utf-8") as f:
        return f.read()


def test_keyless_runtime_contract():
    src = _src()
    # penjaga KUAT: satu-satunya env yang dibaca harus TELEGRAM (bukan kunci API)
    envs = set(re.findall(r'os\.environ\.get\("([A-Z_]+)"', src))
    assert envs <= {"TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"}, f"env terlarang: {envs}"
    # penjaga URL: hanya GitHub raw (state) + Telegram — tidak ada endpoint ber-kunci
    urls = set(re.findall(r'https?://([a-z.]+)/', src))
    assert urls <= {"raw.githubusercontent.com", "api.telegram.org"}, f"domain terlarang: {urls}"
    assert "yfinance" in src and "DX-Y.NYB" in src, "sumber keyless Yahoo wajib dipakai"


def test_honest_labels():
    src = _src()
    assert "bukan sinyal trading" in src
    norm = re.sub(r"\s+", " ", src.replace("'", "").replace('"', ""))
    assert "menunggu sinyal resmi bot utama" in norm


def test_bucket_cutoffs():
    sys.path.insert(0, REPO)
    import fund1_bot as f
    assert f.bucket_of(0.50) == "GOLD-FRIENDLY"
    assert f.bucket_of(-0.50) == "GOLD-HOSTILE"
    assert f.bucket_of(0.0) == "NETRAL"
    assert f.bucket_of(None) == "NETRAL"
    assert f.bucket_of(f.BUCKET_HI) == "GOLD-FRIENDLY" and f.bucket_of(f.BUCKET_LO) == "GOLD-HOSTILE"


def test_update_regime_persistence():
    sys.path.insert(0, REPO)
    import fund1_bot as f
    # hari-1 netral->friendly: belum flip
    c, cand, n, flip = f.update_regime("NETRAL", "", 0, "GOLD-FRIENDLY")
    assert (c, cand, n, flip) == ("NETRAL", "GOLD-FRIENDLY", 1, False)
    # hari-2 tetap friendly -> FLIP
    c, cand, n, flip = f.update_regime("NETRAL", "GOLD-FRIENDLY", 1, "GOLD-FRIENDLY")
    assert (c, cand, n, flip) == ("GOLD-FRIENDLY", "GOLD-FRIENDLY", 2, True)
    # bolak-balik 1 hari tidak pernah flip (anti-whipsaw)
    c, cand, n, flip = f.update_regime("NETRAL", "GOLD-HOSTILE", 1, "GOLD-FRIENDLY")
    assert (c, flip) == ("NETRAL", False)
    # kembali ke rezim asal -> streak reset
    c, cand, n, flip = f.update_regime("GOLD-FRIENDLY", "GOLD-HOSTILE", 1, "GOLD-FRIENDLY")
    assert (c, cand, n, flip) == ("GOLD-FRIENDLY", "GOLD-FRIENDLY", 0, False)


def test_rolling_z_point_in_time():
    sys.path.insert(0, REPO)
    import fund1_bot as f
    s = pd.Series(np.sin(np.linspace(0, 20, 500)))
    z = f.rolling_z_score(s, window=100)
    # nilai awal (belum cukup window) harus NaN — tidak memakai data masa depan
    assert z.iloc[:99].isna().all()
    assert z.iloc[-1] == z.iloc[-1]  # bukan NaN di ujung
    assert z.abs().max() <= 1.0 + 1e-9


def test_workflow_contract():
    y = yaml.safe_load(open(os.path.join(REPO, ".github/workflows/fund1_bot.yml"), encoding="utf-8"))
    assert y[True]["schedule"][0]["cron"] == "15 7 * * *", "cron FUND-1 wajib 15 7 * * *"
    assert y["concurrency"]["group"] == "fund1-pipeline", "grup concurrency sendiri"
    assert y["concurrency"]["cancel-in-progress"] is False
    perms = y["permissions"]
    assert perms.get("contents") == "write"
    steps = y["jobs"]["fund1"]["steps"]
    persist = [s for s in steps if "Persist" in s.get("name", "")][0]["run"]
    assert "cp -f fund1_state.json /tmp/" in persist
    assert "rm -f fund1_state.json" in persist, "wajib rm sebelum checkout (pelajaran SIRINE v1.1.2)"
    assert "checkout -B" in persist and "sleep 5" in persist


def test_message_nan_component_honest():
    sys.path.insert(0, REPO)
    import fund1_bot as f
    msg = f.build_message(-0.70, "NETRAL", -0.70, float("nan"), False, "NETRAL")
    assert "nan" not in msg.lower(), "pesan tidak boleh mencetak NaN mentah"
    assert "N/A (data kurang)" in msg, "komponen NaN wajib dilabel jujur N/A"
    msg2 = f.build_message(0.5, "GOLD-FRIENDLY", 0.5, -0.2, False, "GOLD-FRIENDLY")
    assert "+0.50" in msg2 and "-0.20" in msg2, "komponen valid tetap terformat"


def test_vix_spike_threshold_causal():
    sys.path.insert(0, REPO)
    import fund1_bot as f
    rng = np.random.default_rng(11)
    s = pd.Series(20 + rng.normal(0, 3, 500).cumsum().clip(10, 60))
    spike, detail = f.vix_fear_spike(s)
    mom = s.diff(20)
    thr_expected = mom.iloc[:-1].expanding(min_periods=252).quantile(0.80).iloc[-1]
    assert spike == bool(mom.iloc[-1] > thr_expected), "ambang wajib shift(1) — tanpa hari ini"
    assert (detail is None) or ("ambang-q80" in detail)
    # seri pendek (< min_periods) -> tidak pernah spike
    spike2, _ = f.vix_fear_spike(s.iloc[:100])
    assert spike2 is False


def test_message_vix_note_honest():
    sys.path.insert(0, REPO)
    import fund1_bot as f
    msg_plain = f.build_message(-0.7, "NETRAL", -0.7, 0.2, False, "NETRAL")
    assert "fear-spike" not in msg_plain
    msg_spike = f.build_message(0.5, "GOLD-FRIENDLY", 0.5, 0.2, False, "NETRAL",
                                "Δ20 +9.1 > ambang-q80 +7.2")
    assert "fear-spike VIX aktif" in msg_spike and "BUKAN sinyal" in msg_spike

"""quant_ml.py — CUSUM Filter, Triple Barrier Labeling, Meta-Labeling.

Referensi: López de Prado, "Advances in Financial Machine Learning" (Hudson &
Thames implementasi publik sebagai rujukan konsep).

DISIPLIN ANTI-LEAKAGE (jujur & eksplisit):
- Fitur (meta_features) HANYA memakai data <= t. Diujikan otomatis
  (TestAntiLookAhead di backtest_and_tests.py).
- Label Triple Barrier MEMANG melihat jalur harga SETELAH event — itu
  definisinya (label = hasil event). Yang dilarang: fitur mengetahui label.
- Validasi model: TimeSeriesSplit (folds berurutan), BUKAN random shuffle.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd


def _cfg(section: str, key: str) -> float:
    from config import get
    return get(section, key)


# ---------------------------------------------------------------------------
# 1. CUSUM Filter — event-based sampling kausal
# ---------------------------------------------------------------------------
def cusum_filter(close: pd.Series, vol: pd.Series,
                 threshold_vol_mult: Optional[float] = None) -> List[int]:
    """CUSUM dua sisi (S+ / S−) pada LOG-RETURN, ambang = mult * vol bar tsb.

    v4.8.1 PERBAIKAN UNIT: dulu memakai selisih dolar (close.diff) vs ambang
    skala log-return — mismatch skala membuat hampir tiap bar jadi event
    (2.168/2.199 bar). Kini keduanya skala log-return, event hanya pergerakan
    bermakna. S di-reset ke 0 setelah event (standar López de Prado). Kausal.
    """
    mult = float(threshold_vol_mult if threshold_vol_mult is not None
                 else _cfg("quant_ml", "cusum_threshold_vol"))
    close = close.astype(float)
    ret = np.log(close / close.shift(1)).fillna(0.0)  # log-return: skala sama dgn vol
    events: List[int] = []
    s_pos = 0.0
    s_neg = 0.0
    for t in range(1, len(close)):
        v = float(vol.iloc[t]) if pd.notna(vol.iloc[t]) else None
        if v is None or v <= 0:
            continue
        thr = mult * v
        r = float(ret.iloc[t])
        s_pos = max(0.0, s_pos + r)
        s_neg = min(0.0, s_neg + r)
        if s_pos >= thr:
            events.append(t)
            s_pos = 0.0
        elif s_neg <= -thr:
            events.append(t)
            s_neg = 0.0
    return events


# ---------------------------------------------------------------------------
# 2. Triple Barrier Labeling
# ---------------------------------------------------------------------------
def triple_barrier_labels(close: pd.Series, events: List[int], vol: pd.Series,
                          pt_mult: Optional[float] = None, sl_mult: Optional[float] = None,
                          vertical_bars: Optional[int] = None) -> pd.DataFrame:
    """Label setiap event dengan tiga penghalang (diuji di unit test).

    - Upper barrier : close event + pt_mult * vol_event  -> label +1 bila tersentuh
      SEBELUM lower/vertical.
    - Lower barrier : close event - sl_mult * vol_event  -> label -1.
    - Vertical      : `vertical_bars` bar ke depan       -> label 0 (timeout).
    Aturan sentuh sekaligus dalam satu bar (gap ekstrem): prioritas konservatif
    = -1 (SL lebih dulu — asumsi biaya/eksekusi terburuk, selaras disiplin bot).

    v4.8.1 PERBAIKAN UNIT: barrier kini PERSENTASE terhadap volatilitas return
    (upper = c0 * (1 + pt_mult*vol), lower = c0 * (1 - sl_mult*vol)) — dulu
    barrier ditambahkan absolut dalam dolar sementara vol ber-skala log-return
    (~0.0015), membuat barrier hanya ~0.2 sen di harga 3700 dan semua label
    menjadi noise. `vol` yang diharapkan: std log-return (kolom ret_vol).
    """
    pt = float(pt_mult if pt_mult is not None else _cfg("quant_ml", "tb_pt_mult"))
    sl = float(sl_mult if sl_mult is not None else _cfg("quant_ml", "tb_sl_mult"))
    vb = int(vertical_bars if vertical_bars is not None else _cfg("quant_ml", "tb_vertical_bars"))

    n = len(close)
    rows = []
    for t0 in events:
        if t0 >= n:
            continue
        c0 = float(close.iloc[t0])
        v = float(vol.iloc[t0]) if pd.notna(vol.iloc[t0]) else None
        if v is None or v <= 0:
            continue
        upper, lower = c0 * (1.0 + pt * v), c0 * (1.0 - sl * v)
        label = 0
        hit_bar = None
        for j in range(t0 + 1, min(t0 + 1 + vb, n)):
            c = float(close.iloc[j])
            if c <= lower:            # SL dulu bila sentuh dua-duanya (konservatif)
                label, hit_bar = -1, j
                break
            if c >= upper:
                label, hit_bar = 1, j
                break
        rows.append({"event_idx": t0, "close_event": round(c0, 4), "upper": round(upper, 4),
                     "lower": round(lower, 4), "label": label,
                     "hit_idx": hit_bar, "vertical_timeout": label == 0})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# 3. Fitur konteks untuk Meta-Labeling (kausal penuh)
# ---------------------------------------------------------------------------
def meta_features(df: pd.DataFrame, event_idx: int, direction: int) -> Optional[np.ndarray]:
    """Vektor fitur konteks pada event (SEMUA kolom dihitung kausal di data_pipeline).

    direction: +1 (BUY) / -1 (SELL) — arah dari model PRIMER, bukan dari fitur masa depan.
    """
    row = df.iloc[event_idx]
    cols = ["atr_z", "ret_vol", "rsi", "zscore", "momentum_10",
            "hour_sin", "hour_cos", "dist_swing_hi", "dist_swing_lo",
            "ema_gap", "ret_3", "vol_ratio"]  # v4.8.1: fitur konteks diperkaya
    vals = []
    for c in cols:
        v = row[c]
        if pd.isna(v):
            return None  # fitur tidak lengkap = event dibuang, bukan diisi angka karangan
        vals.append(float(v))
    # Fitur interaksi arah (kausal): momentum/z-score/ema_gap dinormalisasi arah sinyal
    mom, zs, gap = vals[4], vals[3], vals[9]
    vals.append(direction * mom)
    vals.append(direction * zs)
    vals.append(direction * gap)
    vals.append(float(direction))
    return np.array(vals, dtype=float)


# ---------------------------------------------------------------------------
# 4. Meta-Labeling dgn TimeSeriesSplit (tanpa kebocoran)
# ---------------------------------------------------------------------------
def train_meta_model(X: np.ndarray, y: np.ndarray, min_samples: Optional[int] = None) -> Dict:
    """Latih meta-classifier (GradientBoosting) dgn TimeSeriesSplit.

    Return dict jujur: model terlatih (bila cukup sampel), per-fold OOS
    accuracy/AUC, jumlah sampel, dan `usable` (False bila sampel < min —
    pemanggil WAJIB menolak memakai probabilitas bila usable=False).
    """
    from sklearn.ensemble import GradientBoostingClassifier
    from sklearn.metrics import accuracy_score, roc_auc_score
    from sklearn.model_selection import TimeSeriesSplit

    if min_samples is None:
        min_samples = int(_cfg("quant_ml", "meta_min_samples"))
    n = len(y)
    if n < min_samples:
        return {"usable": False, "reason": f"sampel {n} < minimum {min_samples} "
                "(aturan bukti: label PRELIMINER, tidak boleh produksi)",
                "n_samples": n, "folds": []}

    splits = int(_cfg("quant_ml", "ts_splits"))
    rs = int(_cfg("quant_ml", "random_state"))
    tscv = TimeSeriesSplit(n_splits=splits)
    folds = []
    for k, (tr, te) in enumerate(tscv.split(X), start=1):
        if len(np.unique(y[tr])) < 2 or len(np.unique(y[te])) < 2:
            folds.append({"fold": k, "usable": False,
                          "reason": "kelas tidak seimbang di fold ini"})
            continue
        clf = GradientBoostingClassifier(random_state=rs)
        clf.fit(X[tr], y[tr])
        prob = clf.predict_proba(X[te])[:, 1]
        acc = float(accuracy_score(y[te], (prob >= 0.60).astype(int)))
        try:
            auc = float(roc_auc_score(y[te], prob))
        except ValueError:
            auc = None
        folds.append({"fold": k, "usable": True, "n_train": len(tr), "n_test": len(te),
                      "oos_accuracy_at_060": round(acc, 4), "oos_auc": auc})

    final = GradientBoostingClassifier(random_state=rs)
    final.fit(X, y)
    usable_folds = [f for f in folds if f.get("usable")]
    return {
        "usable": len(usable_folds) >= 2,
        "n_samples": n,
        "folds": folds,
        "model": final,
        "note": "usable=True berarti >=2 fold OOS teruji; TETAP bukan janji profit",
    }


def meta_probability(model_info: Dict, X_row: np.ndarray) -> Optional[float]:
    """Probabilitas sukses satu sinyal. None bila model tidak usable (fail-closed)."""
    if not model_info.get("usable"):
        return None
    prob = float(model_info["model"].predict_proba(X_row.reshape(1, -1))[0, 1])
    return prob


# ---------------------------------------------------------------------------
# 5. Evaluasi filter meta pada data OOS (untuk backtest walk-forward)
# ---------------------------------------------------------------------------
def evaluate_meta_gate(y_true: np.ndarray, prob: np.ndarray,
                       threshold: Optional[float] = None) -> Dict:
    """Sensitivitas/akurasi sederhana dari gate prob >= threshold (angka jujur)."""
    thr = float(threshold if threshold is not None else _cfg("quant_ml", "meta_prob_threshold"))
    passed = prob >= thr
    n_pass = int(passed.sum())
    if n_pass == 0:
        return {"threshold": thr, "n_pass": 0, "winrate_pass": None,
                "note": "tidak ada sinyal lewat gate (bot diam = perilaku sah)"}
    return {
        "threshold": thr,
        "n_pass": n_pass,
        "winrate_pass": round(float(y_true[passed].mean()), 4),
        "winrate_all": round(float(y_true.mean()), 4),
        "lift": round(float(y_true[passed].mean() - y_true.mean()), 4),
    }

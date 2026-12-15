"""Point-in-time market data loader for SENTINEL.

Blueprint guardrail #1: zero look-ahead. This module is the single gatekeeper
for historical data. Rules enforced here:

1. Index must be a tz-aware UTC DatetimeIndex (regenerated deterministically).
2. Only CLOSED bars are ever returned: if the caller passes ``as_of``, every bar
   whose session-close is strictly after ``as_of`` is dropped. A bar is closed
   at ``open_ts + bar_seconds`` (label=left convention).
3. Data provenance is explicit: every frame carries a ``source`` attribute so a
   report can never silently mix feeds (house lesson from RN-002 R-4).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = REPO_ROOT / "xau-paper" / "data"

BAR_SECONDS = {"30m": 1800, "1h": 3600, "4h": 14400, "1d": 86400}

# xau-paper cache naming: xauusd_{h1,h4,d1,m1,m5,m15}.parquet
_FILE_ALIAS = {"1h": "h1", "4h": "h4", "1d": "d1"}


@dataclass
class Dataset:
    df: pd.DataFrame
    source: str
    interval: str

    @property
    def n_bars(self) -> int:
        return len(self.df)


def _validate(df: pd.DataFrame, source: str) -> pd.DataFrame:
    required = {"Open", "High", "Low", "Close", "Volume"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"[sentinel:data] {source} missing columns: {sorted(missing)}")
    if not isinstance(df.index, pd.DatetimeIndex) or df.index.tz is None:
        raise ValueError(f"[sentinel:data] {source} index must be tz-aware DatetimeIndex (UTC)")
    df = df.sort_index()
    if not df.index.is_monotonic_increasing:
        raise ValueError(f"[sentinel:data] {source} index not monotonic")
    return df


def load_parquet(
    interval: str = "1h",
    data_dir: Optional[os.PathLike | str] = None,
    as_of: Optional[pd.Timestamp] = None,
) -> Dataset:
    """Load a closed-bar XAUUSD dataset from the shared Dukascopy parquet cache.

    ``as_of`` implements point-in-time discipline: bars closing after ``as_of``
    are dropped BEFORE anything downstream can see them.
    """
    if interval not in BAR_SECONDS:
        raise ValueError(f"[sentinel:data] unsupported interval {interval!r}; use one of {sorted(BAR_SECONDS)}")
    base = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    if interval == "30m":
        # derived on the fly from the M1 cache (label=left, closed=left, causal)
        m1_path = base / "xauusd_m1.parquet"
        if not m1_path.exists():
            raise FileNotFoundError(
                f"[sentinel:data] {m1_path} not found. Regenerate via xau-paper/research/fetch_data.py."
            )
        raw = pd.read_parquet(m1_path)
        if "ts" in raw.columns:
            raw = raw.set_index("ts")
        raw.index = pd.DatetimeIndex(raw.index).tz_convert("UTC")
        raw = raw.rename(columns={c: c.capitalize() for c in raw.columns})
        raw = _validate(raw, str(m1_path.name))[["Open", "High", "Low", "Close", "Volume"]]
        if as_of is not None:
            as_of = pd.Timestamp(as_of)
            if as_of.tz is None:
                as_of = as_of.tz_localize("UTC")
            close_ts = raw.index + pd.Timedelta(minutes=1)
            raw = raw.loc[close_ts <= as_of]
        g = raw.resample("30min", label="left", closed="left")
        df = pd.DataFrame(
            {
                "Open": g["Open"].first(), "High": g["High"].max(),
                "Low": g["Low"].min(), "Close": g["Close"].last(),
                "Volume": g["Volume"].sum(),
            }
        ).dropna(subset=["Open", "High", "Low", "Close"])
        return Dataset(df=df, source="dukascopy:m1->30m", interval="30m")
    path = base / f"xauusd_{_FILE_ALIAS[interval]}.parquet"
    if not path.exists():
        # 30m is derived from M1 upstream; 4h/1d derive from H1.
        raise FileNotFoundError(
            f"[sentinel:data] {path} not found. Regenerate via xau-paper/research/fetch_data.py "
            "(keyless Dukascopy pipeline) before using SENTINEL."
        )
    df = pd.read_parquet(path)
    if "ts" in df.columns:
        df = df.set_index("ts")
    df.index = pd.DatetimeIndex(df.index).tz_convert("UTC")
    df = df.rename(columns={c: c.capitalize() for c in df.columns})
    df = _validate(df, str(path.name))
    df = df[["Open", "High", "Low", "Close", "Volume"]]

    if as_of is not None:
        as_of = pd.Timestamp(as_of)
        if as_of.tz is None:
            as_of = as_of.tz_localize("UTC")
        close_ts = df.index + pd.Timedelta(seconds=BAR_SECONDS[interval])
        df = df.loc[close_ts <= as_of]

    ds = Dataset(df=df, source=f"dukascopy:{path.name}", interval=interval)
    return ds


def resample(ds: Dataset, rule: str) -> Dataset:
    """Resample to a higher timeframe, label=left/closed=left (house convention)."""
    g = ds.df.resample(rule, label="left", closed="left")
    out = pd.DataFrame(
        {
            "Open": g["Open"].first(),
            "High": g["High"].max(),
            "Low": g["Low"].min(),
            "Close": g["Close"].last(),
            "Volume": g["Volume"].sum(),
        }
    ).dropna(subset=["Open", "High", "Low", "Close"])
    return Dataset(df=out, source=f"{ds.source}|resampled-{rule}", interval=rule)

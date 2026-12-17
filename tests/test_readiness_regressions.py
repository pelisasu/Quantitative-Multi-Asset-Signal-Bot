"""Regression coverage for safety gates and research accounting."""
import sqlite3
import subprocess
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest
import yaml

import bot
import multi_feed_loader as feeds
import quant_ml
from sentinel.backtest.engine import run_backtest
from sentinel.backtest.friction import Friction
from sentinel.config import SentinelConfig
from sentinel.execution.paper import PaperBroker
from sentinel.risk.engine import RiskEngine
from sentinel.strategy.engine import StrategyParams, StrategySignal


def test_missing_or_invalid_calibration_stops_before_evaluation():
    with patch.object(bot, "rollover_blackout") as next_gate:
        for value in ({}, {"XAUUSD:SWING": {}}, {"XAUUSD:SWING": {"enabled": False}}):
            assert bot.evaluate_signal("XAUUSD", "SWING", value) is None
        next_gate.assert_not_called()
    with patch.object(bot, "rollover_blackout", return_value=True) as next_gate:
        bot.evaluate_signal("XAUUSD", "SWING", {"XAUUSD:SWING": {"enabled": True, "updated_at": bot.now_utc_iso()}})
        next_gate.assert_called_once()


def test_stale_calibration_stops_before_evaluation():
    old = (bot.now_utc() - timedelta(hours=bot.CALIBRATE_INTERVAL_H + 1)).isoformat()
    with patch.object(bot, "rollover_blackout") as next_gate:
        assert bot.evaluate_signal("XAUUSD", "SWING", {"XAUUSD:SWING": {"enabled": True, "updated_at": old}}) is None
        next_gate.assert_not_called()


def test_retry_requires_live_price_and_positive_stop_distance():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE signals (id INTEGER PRIMARY KEY, ts TEXT, bar_ts TEXT, instrument TEXT, mode TEXT, message TEXT, signal_id TEXT, entry REAL, sl REAL, direction TEXT, notified INTEGER)")
    now = bot.now_utc().strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute("INSERT INTO signals VALUES (1, ?, NULL, 'XAUUSD', 'SWING', 'msg', NULL, 100, 95, 'BUY', 0)", (now,))
    with patch.object(bot, "TELEGRAM_BOT_TOKEN", "test"), patch.object(bot, "TELEGRAM_CHAT_ID", "test"), \
         patch.object(bot, "news_blackout", return_value=False), patch.object(bot, "rollover_blackout", return_value=False), \
         patch.object(bot, "fetch_live_microstructure", return_value={"price": None}), \
         patch.object(bot, "_notify_all") as notify:
        bot.retry_pending_notifications(conn)
        notify.assert_not_called()
    assert conn.execute("SELECT notified FROM signals").fetchone()[0] == 0


def test_retry_waits_until_monitoring_succeeds():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE signals (id INTEGER PRIMARY KEY, ts TEXT, bar_ts TEXT, instrument TEXT, mode TEXT, message TEXT, signal_id TEXT, entry REAL, sl REAL, direction TEXT, notified INTEGER)")
    now = bot.now_utc().strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute("INSERT INTO signals VALUES (1, ?, NULL, 'XAUUSD', 'SWING', 'msg', 'sig', 100, 95, 'BUY', 0)", (now,))
    with patch.object(bot, "TELEGRAM_BOT_TOKEN", "test"), patch.object(bot, "TELEGRAM_CHAT_ID", "test"), \
         patch.object(bot, "_notify_all") as notify:
        bot.retry_pending_notifications(conn, set())
        notify.assert_not_called()
    assert conn.execute("SELECT notified FROM signals").fetchone()[0] == 0


def test_monitoring_requires_latest_closed_bar_for_retry():
    conn = sqlite3.connect(":memory:")
    bot.db_init(conn)
    now = bot.now_utc()
    conn.execute("INSERT INTO open_trades (opened_ts,instrument,mode,direction,entry,initial_sl,sl,tp1,tp2,tp3,lot,last_bar_ts,source,signal_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (now.isoformat(), "XAUUSD", "SWING", "BUY", 100, 95, 95, 102, 105, 110, .01, now.isoformat(), "feed", "sig"))
    latest = pd.Timestamp(now).floor("h") - pd.Timedelta(hours=1)
    with patch.object(bot, "market_open", return_value=True), patch.object(bot, "fetch_pair_locked") as fetch:
        fetch.return_value = (None, pd.DataFrame({"Open": [100.]}, index=[latest - pd.Timedelta(hours=3)]), "feed")
        assert "sig" not in bot.monitor_open_trades(conn)
        fetch.return_value = (None, pd.DataFrame({"Open": [100.]}, index=[latest]), "feed")
        assert "sig" in bot.monitor_open_trades(conn)


def test_live_signal_is_not_sent_without_quote():
    conn = sqlite3.connect(":memory:")
    bot.db_init(conn)
    sig = {"instrument": "XAUUSD", "mode": "SWING", "direction": "BUY", "bar_ts": bot.now_utc_iso(),
           "entry": 100.0, "sl": 95.0, "risk_usd": 5.0, "score": 80, "adx": 30.0}
    with patch.object(bot, "monitor_open_trades", return_value=set()), \
         patch.object(bot, "retry_pending_notifications"), patch.object(bot, "check_circuit_breaker"), \
         patch.object(bot, "update_weekly_lock"), patch.object(bot, "early_warning_update", return_value=1.0), \
         patch.object(bot, "hibernation_active", return_value=False), patch.object(bot, "weekly_drawdown_locked", return_value=False), \
         patch.object(bot, "_active_instruments", return_value=["XAUUSD"]), patch.object(bot, "market_open", return_value=True), \
         patch.object(bot, "ENABLE_SCALPING", False), patch.object(bot, "ENABLE_INTRADAY", False), \
         patch.object(bot, "load_calibrated_params", return_value={}), patch.object(bot, "evaluate_signal", return_value=sig), \
         patch.object(bot, "cooldown_ok", return_value=(True, "ok")), \
         patch.object(bot, "fetch_live_microstructure", return_value={"price": None}), \
         patch.object(bot, "_notify_all") as notify:
        bot.run_live(conn)
        notify.assert_not_called()
    assert conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0] == 0


@pytest.mark.parametrize("workflow", ["signal_bot.yml", "bot_audit.yml"])
def test_workflow_restores_state_data_over_stale_cache(tmp_path, workflow):
    """RN-047: state-data WAJIB selalu menang atas cache Actions. Dulu "if
    [ ! -f ]" membuat lineage cache lama menggulir balik state audit (5 audit
    sukses 2026-12-16 tapi last_audit_ts tertinggal 01:14 di state-data)."""
    def git(*args, cwd):
        subprocess.run(["git", *args], cwd=cwd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    remote = tmp_path / "remote.git"
    git("init", "--bare", str(remote), cwd=tmp_path)
    source = tmp_path / "source"
    source.mkdir()
    git("init", "-b", "state-data", cwd=source)
    git("config", "user.email", "test@example.invalid", cwd=source)
    git("config", "user.name", "Test", cwd=source)
    (source / "trading_signals_v4_2.db").write_text("branch db (fresh)")
    (source / "calibrated_params_v4_2.json").write_text("branch calibration")
    git("add", ".", cwd=source)
    git("commit", "-m", "state", cwd=source)
    git("remote", "add", "origin", str(remote), cwd=source)
    git("push", "origin", "state-data", cwd=source)
    work = tmp_path / "work"
    git("clone", "--branch", "state-data", str(remote), str(work), cwd=tmp_path)
    (work / "trading_signals_v4_2.db").write_text("stale cache db")
    (work / "calibrated_params_v4_2.json").unlink()
    config = yaml.safe_load((Path(__file__).parents[1] / ".github" / "workflows" / workflow).read_text())
    steps = next(iter(config["jobs"].values()))["steps"]
    script = next(step["run"] for step in steps if step.get("name", "").startswith("Restore durable state"))
    subprocess.run(["bash", "-e", "-c", script], cwd=work, check=True, capture_output=True, text=True)
    assert (work / "trading_signals_v4_2.db").read_text() == "branch db (fresh)"
    assert (work / "calibrated_params_v4_2.json").read_text() == "branch calibration"


@pytest.mark.parametrize("direction,sl,low,high", [("long", 99, 98, 103), ("short", 101, 97, 102)])
def test_sentinel_entry_bar_checks_stop_before_target(direction, sl, low, high):
    idx = pd.date_range("2026-01-01", periods=2, freq="h", tz="UTC")
    frame = pd.DataFrame({"Open": [100, 100], "High": [100, high], "Low": [100, low], "Close": [100, 100]}, index=idx)
    sig = StrategySignal(idx[0], direction, 100, sl, "regression")
    result = run_backtest(frame, SentinelConfig(), Friction(0, 0, 0), [sig], StrategyParams())
    assert result.n_trades == 1 and result.trades_r[0] < 0


def test_sentinel_settles_open_position_at_end_of_data():
    idx = pd.date_range("2026-01-01", periods=2, freq="h", tz="UTC")
    frame = pd.DataFrame({"Open": [100, 100], "High": [100, 100.5],
                          "Low": [100, 99.5], "Close": [100, 99.75]}, index=idx)
    sig = StrategySignal(idx[0], "long", 100, 99, "regression")
    result = run_backtest(frame, SentinelConfig(), Friction(0, 0, 0), [sig], StrategyParams())
    assert result.n_trades == 1 and result.equity_final < 1000


def test_sentinel_rejects_nonfinite_order_values():
    engine = RiskEngine(SentinelConfig())
    assert not engine.validate_order("long", float("nan"), 99, 1000, bot.now_utc().date()).allowed


def test_paper_restart_restores_exposure(tmp_path):
    cfg = SentinelConfig(balance_usd=1000, risk_pct_per_trade=1, max_open_exposure_pct=2,
                         telegram_bot_token="", telegram_chat_id="")
    path = tmp_path / "paper.db"
    broker = PaperBroker(cfg, RiskEngine(cfg), path)
    assert broker.submit("long", 2000, 1995, 1000)
    assert broker.submit("long", 2000, 1995, 1000)
    restarted = PaperBroker(cfg, RiskEngine(cfg), path)
    assert restarted.submit("long", 2000, 1995, 1000) is None


def test_paper_restart_preserves_daily_kill(tmp_path):
    cfg = SentinelConfig(balance_usd=1000, risk_pct_per_trade=1, max_open_exposure_pct=10,
                         max_daily_drawdown_pct=3, telegram_bot_token="", telegram_chat_id="")
    path = tmp_path / "paper.db"
    broker = PaperBroker(cfg, RiskEngine(cfg), path)
    assert broker.submit("long", 2000, 1995, 1000)
    assert broker.submit("long", 2000, 1995, 960) is None
    restarted = PaperBroker(cfg, RiskEngine(cfg), path)
    assert restarted.submit("long", 2000, 1995, 1000) is None


def test_meta_split_purges_labels_overlapping_test(monkeypatch):
    fits = []
    class Classifier:
        def __init__(self, **kwargs): pass
        def fit(self, x, y): fits.append(x[:, 0].copy()); return self
        def predict_proba(self, x): return np.tile([0.4, 0.6], (len(x), 1))
    monkeypatch.setattr("sklearn.ensemble.GradientBoostingClassifier", Classifier)
    events = np.arange(60)
    result = quant_ml.train_meta_model(events.reshape(-1, 1), events % 2, min_samples=10,
                                       event_idx=events, end_idx=events + 3)
    assert result["usable"]
    assert len(fits) == 6
    for fold, train in enumerate(fits[:-1]):
        first_test = 10 * (fold + 1)
        assert train.max() + 3 < first_test
    assert not quant_ml.train_meta_model(events.reshape(-1, 1), events % 2, min_samples=10)["usable"]


def test_incomplete_barrier_horizon_is_not_timeout():
    prices = pd.Series([100.0, 100.0, 100.0])
    labels = quant_ml.triple_barrier_labels(prices, [0, 1], pd.Series([0.1] * 3), vertical_bars=2)
    assert labels["event_idx"].tolist() == [0]


@pytest.mark.parametrize("direction,expected", [(1, -1), (-1, 1)])
def test_barrier_same_candle_uses_directional_stop(direction, expected):
    close = pd.Series([100.0, 100.0, 100.0])
    labels = quant_ml.triple_barrier_labels(close, [0], pd.Series([0.01] * 3),
        high=pd.Series([100.0, 103.0, 100.0]), low=pd.Series([100.0, 97.0, 100.0]),
        directions={0: direction}, vertical_bars=2)
    assert labels.iloc[0]["label"] == expected


def test_coinbase_four_hour_bars_are_aggregated_from_hourly(monkeypatch):
    calls = []
    class Response:
        def raise_for_status(self): pass
        def json(self):
            return [[i * 3600, 100 + i, 102 + i, 101 + i, 101.5 + i, 10] for i in range(8)]
    def get(url, **kwargs): calls.append(url); return Response()
    monkeypatch.setattr(feeds.requests, "get", get)
    result = feeds.fetch_coinbase_paxg("4h")
    assert len(result) == 2
    assert result.iloc[0]["open"] == 101
    assert result.iloc[0]["close"] == 104.5
    assert result.iloc[0]["volume"] == 40
    assert "granularity=3600" in calls[0]

"""Guard SIRINE-1 (bot terpisah): kontrak workflow + perilaku deteksi inti."""
import yaml, importlib.util, pandas as pd, numpy as np

def _load_module():
    spec = importlib.util.spec_from_file_location("sirine_bot", "sirine_bot.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m

def test_workflow_contract():
    y = yaml.safe_load(open(".github/workflows/sirine_bot.yml", encoding="utf-8"))
    trig = y[True] if True in y else y["on"]
    crons = [s["cron"] for s in trig["schedule"]]
    # RN-044: slot kedua ":41" = keep-alive anti-drop GitHub cron (jam yang sama,
    # bebas dari menit produksi {5,35} & audit).
    assert crons == ["11 * * * *", "41 * * * *"], "jadwal per jam :11 + keep-alive :41"
    for c in crons:
        minute = int(c.split()[0])
        prod = {3, 9, 18, 24, 33, 39, 48}
        assert minute not in prod and minute not in {5, 35}
    assert y["concurrency"]["group"] == "sirine-pipeline", "grup concurrency terpisah dari bot-pipeline"
    assert y["permissions"]["contents"] == "write"

def test_detection_fires_on_crash():
    m = _load_module()
    rng = np.random.default_rng(7)
    px = np.concatenate([np.full(100, 3700.0) + rng.normal(0, 1, 100).cumsum(),
                         3700 - np.linspace(0, 60, 20)])
    df = pd.DataFrame({"Open": px, "High": px + 2, "Low": px - 2, "Close": px},
                      index=pd.date_range("2026-12-14", periods=120, freq="1h", tz="UTC"))
    alerts, _, rv, _ = m.detect(df)
    assert ("oversold" in alerts) or ("break_down" in alerts)
    assert 0 <= rv <= 100

def test_honesty_disclaimer_in_source():
    src = open("sirine_bot.py", encoding="utf-8").read()
    assert "bukan sinyal trading" in src.lower(), "wajib jujur: alert bukan sinyal"
    assert "sinyal resmi bot utama" in src


def test_select_new_cooldown_logic():
    from datetime import datetime, timezone, timedelta
    m = _load_module()
    now = datetime.now(timezone.utc)
    alerts = {"oversold": "tes oversold", "break_up": "tes break"}
    # state kosong -> semua alert terbang
    fired, st = m.select_new(alerts, {}, now)
    assert {k for k, _ in fired} == {"oversold", "break_up"}
    assert st["oversold"] == now.isoformat()
    # baru saja alert 5 jam lalu -> ditahan cooldown (20 jam)
    fresh = {"oversold": (now - timedelta(hours=5)).isoformat()}
    fired2, _ = m.select_new(alerts, fresh, now)
    assert {k for k, _ in fired2} == {"break_up"}
    # alert 21 jam lalu -> boleh bunyi lagi
    old = {"oversold": (now - timedelta(hours=21)).isoformat()}
    fired3, _ = m.select_new(alerts, old, now)
    assert {k for k, _ in fired3} == {"oversold", "break_up"}
    # state korup (format aneh) -> tidak crash, alert tetap terbang
    fired4, _ = m.select_new(alerts, {"oversold": "tanggal-rusak"}, now)
    assert {k for k, _ in fired4} == {"oversold", "break_up"}


def test_heartbeat_written_on_run():
    src = open("sirine_bot.py", encoding="utf-8").read()
    assert "_heartbeat" in src, "denyut jantung wajib ada di state"
    assert "keluar rapi tanpa evaluasi" in src, "kegagalan data wajib keluar rapi (anti-crash)"
    assert "fetch_dxy_context" in src, "konteks DXY wajib ada"


def test_persist_step_race_safe():
    """v1.1.1: langkah persist wajib tahan-balapan & tahan-checkout-refuse."""
    y = yaml.safe_load(open(".github/workflows/sirine_bot.yml", encoding="utf-8"))
    steps = y["jobs"]["sirine"]["steps"]
    persist = [s for s in steps if s.get("name", "").startswith("Persist")][0]["run"]
    assert "cp -f sirine_state.json /tmp/" in persist, "state wajib diselamatkan ke /tmp"
    assert "rm -f sirine_state.json" in persist, "v1.1.2: file untracked wajib dihapus sebelum checkout -B (git menolak checkout jika file untracked akan tertimpa)"
    assert "checkout -B" in persist, "wajib checkout -B (paksa) — anti 'would be overwritten'"
    assert "sleep 5" in persist, "wajib retry sekali saat balapan dengan bot utama"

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
    assert crons == ["11 * * * *"], "jadwal per jam menit :11 (bebas dari menit produksi & audit)"
    minute = int(crons[0].split()[0])
    prod = {3, 9, 18, 24, 33, 39, 48}
    assert minute not in prod and minute != 5 and minute != 35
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

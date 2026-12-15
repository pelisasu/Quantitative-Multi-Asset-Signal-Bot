"""R-26 PREMIUM FLOW LAB - apakah premium PAXG (emas tokenized) vs GC=F meramal arah emas?
Data gratis: Binance klines PAXGUSDT 15m + Yahoo GC=F 15m. Butuh: pandas, numpy, scipy, yfinance."""
import warnings; warnings.filterwarnings("ignore")
import urllib.request, json
import pandas as pd, numpy as np
import yfinance as yf

def binance_klines(symbol, interval, days):
    out, end = [], None
    need = days*24*4  # 15m
    while len(out) < need:
        url = f"https://api.binance.com/api/v3/klines?symbol={symbol}&interval={interval}&limit=1000"
        if end: url += f"&endTime={end}"
        d = json.loads(urllib.request.urlopen(url, timeout=20).read())
        if not d: break
        out = d + out; end = d[0][0]-1
    df = pd.DataFrame(out, columns=["ot","o","h","l","c","v","ct","qv","n","tb","tq","ig"])
    df["dt"] = pd.to_datetime(df["ot"], unit="ms", utc=True)
    return df.set_index("dt")["c"].astype(float)

paxg = binance_klines("PAXGUSDT","15m",60)
gc = yf.download("GC=F", interval="15m", period="60d", progress=False)["Close"].squeeze("columns")
gc.index = gc.index.tz_convert("UTC"); gc = gc[~gc.index.duplicated()]

j = pd.concat([paxg.rename("paxg"), gc.rename("gc")], axis=1, join="inner").dropna()
j["prem"] = (j.paxg - j.gc)/j.gc*100.0
print(f"bar gabungan: {len(j)} | premium mean={j.prem.mean():.4f}% std={j.prem.std():.4f}%")

for win in [96, 192]:
    z = (j.prem - j.prem.rolling(win).mean())/j.prem.rolling(win).std()
    for h in [4, 16]:
        fwd = j.gc.shift(-h)/j.gc - 1.0
        ok = z.notna() & fwd.notna()
        print(f"z_win={win//4}h fwd={h//4}h : IC={z[ok].corr(fwd[ok], method='spearman'):+.4f} n={ok.sum()}")

z96 = (j.prem - j.prem.rolling(96).mean())/j.prem.rolling(96).std()
fwd4h = j.gc.shift(-16)/j.gc - 1.0
ok = z96.notna() & fwd4h.notna()
q = pd.qcut(z96[ok], 5, labels=False, duplicates="drop")
print((fwd4h[ok].groupby(q).mean()*1e4).round(2).to_string())

rng = np.random.default_rng(26)
zv, fv = z96[ok].values, fwd4h[ok].values
ics = [pd.Series(zv).corr(pd.Series(fv[rng.permutation(len(fv))]), method="spearman") for _ in range(200)]
print(f"PLASEBO: IC mean={np.mean(ics):+.4f} p95={np.quantile(ics,0.95):+.4f}")

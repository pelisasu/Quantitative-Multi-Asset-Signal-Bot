"""R-27 WALK-FORWARD: premium PAXG vs GC=F, data 1h ~730 hari, 6 fold, biaya 8bps."""
import warnings; warnings.filterwarnings("ignore")
import urllib.request, json
import pandas as pd, numpy as np
import yfinance as yf

def binance_klines_1h(symbol, days):
    out, end = [], None
    need = days*24
    while len(out) < need:
        url = f"https://api.binance.com/api/v3/klines?symbol={symbol}&interval=1h&limit=1000"
        if end: url += f"&endTime={end}"
        d = json.loads(urllib.request.urlopen(url, timeout=20).read())
        if not d: break
        out = d + out; end = d[0][0]-1
    df = pd.DataFrame(out, columns=["ot","o","h","l","c","v","ct","qv","n","tb","tq","ig"])
    df["dt"] = pd.to_datetime(df["ot"], unit="ms", utc=True)
    return df.set_index("dt")["c"].astype(float)

paxg = binance_klines_1h("PAXGUSDT", 730)
gc = yf.download("GC=F", interval="1h", period="730d", progress=False)["Close"].squeeze("columns")
gc.index = gc.index.tz_convert("UTC"); gc = gc[~gc.index.duplicated()]
j = pd.concat([paxg.rename("paxg"), gc.rename("gc")], axis=1, join="inner").dropna()
j["prem"] = (j.paxg - j.gc)/j.gc*100.0
z = (j.prem - j.prem.rolling(48).mean())/j.prem.rolling(48).std()
print(f"bar: {len(j)} | rentang: {j.index.min().date()} -> {j.index.max().date()}")

# IC per fold (6 fold waktu sama panjang)
z2, gc2 = z, j.gc
fwd16 = gc2.shift(-16)/gc2 - 1.0
ok = z2.notna() & fwd16.notna()
zz, ff = z2[ok], fwd16[ok]
nfold = 6; edges = np.linspace(0, len(zz), nfold+1).astype(int)
print("\nIC per fold (fwd 4h):")
folds_ic = []
for i in range(nfold):
    ic = zz.iloc[edges[i]:edges[i+1]].corr(ff.iloc[edges[i]:edges[i+1]], method="spearman")
    folds_ic.append(ic)
    print(f"  fold{i+1}: {zz.index[edges[i]].date()} s/d {zz.index[min(edges[i+1],len(zz))-1].date()}  IC={ic:+.4f}  n={edges[i+1]-edges[i]}")
print(f"  keseluruhan: IC={zz.corr(ff, method='spearman'):+.4f} | fold negatif: {sum(1 for x in folds_ic if x<0)}/{nfold}")

# Simulasi aturan eksekusi: z<-1 -> LONG emas; z>+1 -> SHORT; maksimum 16 bar (4h); biaya 8 bps per putaran
COST = 8.0  # bps
trades = []
pos = 0; entry_i = None; entry_px = 0.0
px = j.gc.values; zv = z.values; idx = j.index
for i in range(48, len(px)-1):
    if pos != 0:
        held = i - entry_i
        exit_now = (held >= 16) or (pos>0 and zv[i] >= 0) or (pos<0 and zv[i] <= 0)
        if exit_now:
            bps = pos*(px[i]/entry_px-1)*1e4 - COST
            trades.append({"t": idx[i], "dir": pos, "bps": bps})
            pos = 0
        continue
    if zv[i] < -1: pos, entry_i, entry_px = 1, i, px[i]
    elif zv[i] > 1: pos, entry_i, entry_px = -1, i, px[i]
t = pd.DataFrame(trades)
if len(t):
    wins = t[t.bps>0]; losses = t[t.bps<=0]
    pf = wins.bps.sum()/abs(losses.bps.sum()) if len(losses) and losses.bps.sum()!=0 else float("inf")
    bh = (j.gc.iloc[-1]/j.gc.iloc[0]-1)*1e4
    print(f"\nATURAN: n={len(t)} | WR={len(wins)/len(t):.3f} | PF={pf:.2f} | total={t.bps.sum():+.0f}bps | avg={t.bps.mean():+.1f}bps/trade")
    print(f"  Buy&Hold emas periode sama: {bh:+.0f}bps | excess vs B&H: {t.bps.sum()-bh:+.0f}bps")
    # per fold
    bins = [idx[edges[k]] for k in range(nfold)] + [idx[-1]]
    t["fold"] = pd.cut(t.t, bins=bins, labels=False, include_lowest=True)
    print("  per fold:", {int(k): round(v.bps.sum(),0) for k,v in t.groupby("fold", observed=False)})
json.dump({"folds_ic": folds_ic, "n_trades": int(len(t)), "pf": float(pf) if len(t) else None,
           "avg_bps": float(t.bps.mean()) if len(t) else None}, open("/tmp/r27_report.json","w"), default=str)

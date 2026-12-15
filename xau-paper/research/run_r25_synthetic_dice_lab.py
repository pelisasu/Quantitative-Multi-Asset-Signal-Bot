"""R-25 SYNTHETIC DICE LAB — uji 6 keluarga strategi vs random-walk konstanta-vol (profil VOL_88).
Tanpa lookahead: sinyal dihitung di close, posisi dieksekusi di close bar yang sama (dengan biaya spread)."""
import numpy as np, json

SIGMA_BAR = 0.88 * np.sqrt(15/525600)      # vol tahunan 88% -> M15
SPREAD    = 137/1059215                     # 137 poin dari harga ~1.059.215 (0.01293%)
N_PATHS, N_BARS = 120, 8000                 # ~83 hari per jalur
SL, TP    = 2.0*SIGMA_BAR, 3.0*SIGMA_BAR    # R:R 1:1.5
rng = np.random.default_rng(2501)

def rsi(closes, period=14):
    d = np.diff(closes); up = np.where(d>0, d, 0.0); dn = np.where(d<0, -d, 0.0)
    out = np.full(len(closes), 50.0)
    for i in range(period, len(closes)):
        au, ad = up[i-period:i].mean(), dn[i-period:i].mean()
        out[i] = 100.0 if ad==0 else (50.0 if au==0 else 100 - 100/(1+au/ad))
    return out

def run_strategy(logp, kind):
    """return list R per trade (R = (pnl - spread)/jarak_SL)"""
    p = np.exp(logp); n = len(p)
    pos = 0; entry=sl=tp=0.0; trades=[]
    ma_f = np.convolve(p, np.ones(20)/20, 'valid') if kind in ("macross","zrev","bb") else None
    ma_s = np.convolve(p, np.ones(50)/50, 'valid') if kind in ("macross","zrev","bb") else None
    sd50 = None
    if kind=="zrev":
        pad = np.full(49, p[:50].std()) if False else None
        sd = np.array([p[max(0,i-49):i+1].std() for i in range(n)])  # rolling std 50
    _rsi = rsi(p) if kind=="rsi" else None
    rnd_t = 0
    for i in range(60, n):
        if pos != 0:
            hit_sl = (p[i] <= sl) if pos>0 else (p[i] >= sl)
            hit_tp = (p[i] >= tp) if pos>0 else (p[i] <= tp)
            if hit_sl: trades.append(pos*(p[i]-entry)/SL - SPREAD/SL); pos=0
            elif hit_tp: trades.append(pos*(p[i]-entry)/SL - SPREAD/SL); pos=0
            continue
        sig = 0
        if kind=="macross" and i>=50:
            f, s = ma_f[i-19], ma_s[i-49]
            sig = 1 if f>s else (-1 if f<s else 0)
        elif kind=="mom":
            roc = (p[i]-p[i-20])/p[i-20]
            sig = 1 if roc > 1.5*SIGMA_BAR else (-1 if roc < -1.5*SIGMA_BAR else 0)
        elif kind=="zrev":
            z = (p[i]-ma_s[i-49])/max(sd[i],1e-12)
            if z < -2.0: sig = 1
            elif z > 2.0: sig = -1
        elif kind=="rsi":
            if _rsi[i] < 30: sig = 1
            elif _rsi[i] > 70: sig = -1
        elif kind=="bb":
            m = ma_f[i-19]; d2 = 2*p[max(0,i-19):i+1].std()
            if p[i] > m+d2: sig = 1
            elif p[i] < m-d2: sig = -1
        elif kind=="random":
            rnd_t += 1
            if rnd_t % 40 == 0: sig = 1 if rng.random()<0.5 else -1
        if sig != 0:
            pos = sig; entry = p[i]; sl = entry - pos*SL; tp = entry + pos*TP
    return trades

kinds = ["macross","mom","zrev","rsi","bb","random"]
allres = {k: [] for k in kinds}
for path in range(N_PATHS):
    logp = np.cumsum(rng.normal(0, SIGMA_BAR, N_BARS))
    for k in kinds:
        allres[k].extend(run_strategy(logp, k))

report = {}
for k in kinds:
    t = np.array(allres[k]); n = len(t)
    wr = (t>0).mean(); gross_w = t[t>0].sum(); gross_l = -t[t<0].sum()
    pf = gross_w/gross_l if gross_l>0 else float('inf')
    report[k] = {"n": int(n), "winrate": round(float(wr),3), "pf": round(float(pf),3),
                 "total_R": round(float(t.sum()),1), "avg_R": round(float(t.mean()),4)}
print(json.dumps(report, indent=1))
json.dump({"params":{"sigma_bar":SIGMA_BAR,"spread":SPREAD,"paths":N_PATHS,"bars":N_BARS,
           "sl":SL,"tp":TP,"seed":2501}, "results":report}, open("/tmp/r25/report.json","w"), indent=1)

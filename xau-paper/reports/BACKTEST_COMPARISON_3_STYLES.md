# BACKTEST COMPARISON — XAUUSD 3 GAYA (data asli Dukascopy spot, keyless)

_Dibuat: 2026-12-14 06:28:24.479804+00:00_  
Sumber: Dukascopy BID candles (XAUUSD spot OTC). Biaya: spread $0.30 (rollover $1.50), slippage $0.12/sisi, komisi $3.5/lot/sisi, swap long -$13/short +$1 per lot/malam (Rabu x3, asumsi broker-typical).


## SCALPING — M5 (149,760 bar, 2024-12-16 00:00:00+00:00 s/d 2026-12-11 23:55:00+00:00)

- **IS (60%)**: n=  32 | Net=-15.09% | MaxDD=15.57% | Sharpe=-3.73 | Sortino=-12.84 | Calmar=-1.12 | PF=0.26 | WR=25.0% | Exp=$-4.72 | Biaya=$54.28 | tolakMinLot=0 | kill=MAX_DD
- **WF (20%)**: n=  67 | Net=-7.47% | MaxDD=9.97% | Sharpe=-1.28 | Sortino=-3.54 | Calmar=-2.39 | PF=0.71 | WR=37.3% | Exp=$-1.11 | Biaya=$32.20 | tolakMinLot=41 | kill=-
- **Sensitivity/plateau** (IS+WF): 0/9 kombinasi PF>1 → 0% | PF grid: 0.18, 0.28, 0.27, 0.24, 0.26, 0.41, 0.22, 0.31, 0.49
- **Cost Stress Test** (IS+WF):
  - 1.0x biaya: n=  32 | Net=-15.09% | MaxDD=15.57% | Sharpe=-3.73 | Sortino=-12.84 | Calmar=-0.86 | PF=0.26 | WR=25.0% | Exp=$-4.72 | Biaya=$54.28 | tolakMinLot=0 | kill=MAX_DD
  - 1.5x biaya: n=  28 | Net=-15.27% | MaxDD=15.27% | Sharpe=-4.37 | Sortino=-14.53 | Calmar=-0.89 | PF=0.20 | WR=21.4% | Exp=$-5.45 | Biaya=$77.51 | tolakMinLot=0 | kill=MAX_DD
  - 2.0x biaya: n=   7 | Net=-7.27% | MaxDD=7.27% | Sharpe=-34.03 | Sortino=-34.03 | Calmar=-0.88 | PF=0.00 | WR=0.0% | Exp=$-10.39 | Biaya=$39.10 | tolakMinLot=0 | kill=DAILY_LOSS

### OOS BUTA (20% terakhir — dijalankan 1x):
- n=  75 | Net=-13.40% | MaxDD=15.07% | Sharpe=-2.38 | Sortino=-7.65 | Calmar=-2.63 | PF=0.56 | WR=38.7% | Exp=$-1.79 | Biaya=$42.32 | tolakMinLot=1 | kill=MAX_DD
- **Monte Carlo (1.000 iterasi)**: MaxDD p95=16.89% p99=17.77% (dari modal $1.000)
- Rezim: Bear: n=44, WR=39%, sum=$-81, Sideways: n=12, WR=33%, sum=$-31, Bull: n=19, WR=42%, sum=$-23

## INTRADAY — M15 (49,920 bar, 2024-12-16 00:00:00+00:00 s/d 2026-12-11 23:45:00+00:00)

- **IS (60%)**: n= 104 | Net=-0.60% | MaxDD=14.73% | Sharpe=-0.07 | Sortino=-0.30 | Calmar=-0.05 | PF=0.99 | WR=44.2% | Exp=$-0.06 | Biaya=$50.14 | tolakMinLot=316 | kill=-
- **WF (20%)**: n=   0 | Net=+0.00% | MaxDD=-0.00% | Sharpe=n/a | Sortino=n/a | Calmar=n/a | PF=0.00 | WR=0.0% | Exp=$+0.00 | Biaya=$0.00 | tolakMinLot=80 | kill=-
- **Sensitivity/plateau** (IS+WF): 4/9 kombinasi PF>1 → 44% | PF grid: 0.58, 0.95, 0.60, 1.08, 0.99, 1.16, 0.82, 1.11, 1.10

### OOS BUTA (20% terakhir — dijalankan 1x):
- n=   0 | Net=+0.00% | MaxDD=-0.00% | Sharpe=n/a | Sortino=n/a | Calmar=n/a | PF=0.00 | WR=0.0% | Exp=$+0.00 | Biaya=$0.00 | tolakMinLot=99 | kill=-
- **Monte Carlo (1.000 iterasi)**: MaxDD p95=nan% p99=nan% (dari modal $1.000)
- Rezim: n/a (jumlah trade < 1)

## SWING — H4 (10,956 bar, 2021-12-01 00:00:00+00:00 s/d 2026-11-30 20:00:00+00:00)

- **IS (60%)**: n=   4 | Net=+2.32% | MaxDD=0.75% | Sharpe=0.53 | Sortino=4.56 | Calmar=1.02 | PF=2.53 | WR=25.0% | Exp=$+5.80 | Biaya=$1.84 | tolakMinLot=33 | kill=-
- **WF (20%)**: n=   0 | Net=+0.00% | MaxDD=-0.00% | Sharpe=n/a | Sortino=n/a | Calmar=n/a | PF=0.00 | WR=0.0% | Exp=$+0.00 | Biaya=$0.00 | tolakMinLot=11 | kill=-
- **Sensitivity/plateau** (IS+WF): 2/4 kombinasi PF>1 → 50% | PF grid: 1.91, 2.53, 0.00, 0.00
- **Strict $1.000**: sinyal ditolak min-lot IS+WF = 44
- **Modal Minimum** agar 95% sinyal layak (P95 SL $59.68): **$5,968**
- **Swap stress 2x** (IS+WF): Net=+2.32%

### OOS BUTA (20% terakhir — dijalankan 1x):
- n=   0 | Net=+0.00% | MaxDD=-0.00% | Sharpe=n/a | Sortino=n/a | Calmar=n/a | PF=0.00 | WR=0.0% | Exp=$+0.00 | Biaya=$0.00 | tolakMinLot=5 | kill=-
- **Monte Carlo (1.000 iterasi)**: MaxDD p95=nan% p99=nan% (dari modal $1.000)
- Rezim: n/a (jumlah trade < 1)

## Ringkasan Head-to-Head (OOS Buta)

| Gaya | Net% | MaxDD% | Sharpe | PF | WR% | n | Biaya$ | MC p95 DD% | Tolak MinLot | Modal Min (P95 OOS) |
|---|---|---|---|---|---|---|---|---|---|---|
| SCALPING | -13.40 | 15.07 | -2.38 | 0.56 | 38.7 | 75 | 42.32 | 16.89 | 1 | $1,018 |
| INTRADAY | +0.00 | -0.00 | n/a | 0.00 | 0.0 | 0 | 0.00 | nan | 99 | $2,890 |
| SWING | +0.00 | -0.00 | n/a | 0.00 | 0.0 | 0 | 0.00 | nan | 5 | $10,583 |
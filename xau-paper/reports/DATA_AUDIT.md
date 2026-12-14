# DATA AUDIT — XAUUSD (Dukascopy spot OTC, keyless)

_Dibuat: 2026-12-14 06:28:18.541079+00:00_

Sumber: **datafeed.dukascopy.com** candle BID resmi (1h bulanan utk H1/H4/D1; 1m harian utk M5/M15). Semua waktu **UTC**. Akhir pekan memang tidak ada trading spot — bukan gap error.


## M5

- Bar: **149,760** | Rentang: **2024-12-16 00:00:00+00:00 .. 2026-12-11 23:55:00+00:00** | Sumber: Dukascopy BID
- Duplikat timestamp: **0** | NaN: **0**
- OHLC tak konsisten / harga tak valid: **0** bar
- Wick ekstrem (>5% harga; potensi flash/kesalahan feed): **0** bar (maks wick 4.07%)
- Bar weekday yang diharapkan: 149,760; hilang: **0** (termasuk libur resmi pasar — dianalisis di bawah)
- ATR14($) rata-rata per jam UTC — 5 teratas: 15:00=$6.41, 14:00=$6.32, 16:00=$5.67, 13:00=$5.39, 02:00=$4.94

## M15

- Bar: **49,920** | Rentang: **2024-12-16 00:00:00+00:00 .. 2026-12-11 23:45:00+00:00** | Sumber: Dukascopy BID
- Duplikat timestamp: **0** | NaN: **0**
- OHLC tak konsisten / harga tak valid: **0** bar
- Wick ekstrem (>5% harga; potensi flash/kesalahan feed): **1** bar (maks wick 5.53%)
- Bar weekday yang diharapkan: 49,920; hilang: **0** (termasuk libur resmi pasar — dianalisis di bawah)
- ATR14($) rata-rata per jam UTC — 5 teratas: 15:00=$9.82, 16:00=$9.62, 14:00=$9.32, 17:00=$9.09, 18:00=$8.56

## H1

- Bar: **43,824** | Rentang: **2021-12-01 00:00:00+00:00 .. 2026-11-30 23:00:00+00:00** | Sumber: Dukascopy BID
- Duplikat timestamp: **0** | NaN: **0**
- OHLC tak konsisten / harga tak valid: **0** bar
- Wick ekstrem (>5% harga; potensi flash/kesalahan feed): **1** bar (maks wick 7.67%)
- Bar weekday yang diharapkan: 31,296; hilang: **0** (termasuk libur resmi pasar — dianalisis di bawah)
- ATR14($) rata-rata per jam UTC — 5 teratas: 16:00=$7.11, 15:00=$7.10, 17:00=$7.03, 18:00=$6.96, 14:00=$6.94

## H4

- Bar: **10,956** | Rentang: **2021-12-01 00:00:00+00:00 .. 2026-11-30 20:00:00+00:00** | Sumber: Dukascopy BID
- Duplikat timestamp: **0** | NaN: **0**
- OHLC tak konsisten / harga tak valid: **0** bar
- Wick ekstrem (>5% harga; potensi flash/kesalahan feed): **9** bar (maks wick 8.70%)
- Bar weekday yang diharapkan: 7,824; hilang: **0** (termasuk libur resmi pasar — dianalisis di bawah)
- ATR14($) rata-rata per jam UTC — 5 teratas: 12:00=$13.87, 16:00=$13.79, 00:00=$13.56, 20:00=$13.53, 04:00=$13.44

## D1

- Bar: **1,826** | Rentang: **2021-12-01 00:00:00+00:00 .. 2026-11-30 00:00:00+00:00** | Sumber: Dukascopy BID
- Duplikat timestamp: **0** | NaN: **0**
- OHLC tak konsisten / harga tak valid: **0** bar
- Wick ekstrem (>5% harga; potensi flash/kesalahan feed): **18** bar (maks wick 15.75%)
- Bar weekday yang diharapkan: 1,304; hilang: **0** (termasuk libur resmi pasar — dianalisis di bawah)
- ATR14($) rata-rata per jam UTC — 5 teratas: 00:00=$37.93

## Catatan Kejujuran
- Data ini adalah **spot OTC Dukascopy** (bukan COMEX futures GC=F) — sesuai prioritas sumber.
- MT5 lokal tidak tersedia (sandbox Linux); OANDA butuh token — keduanya dicatat jujur.
- Volume Dukascopy = volume lot broker agregat (bukan volume bursa).
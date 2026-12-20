"""Weekly Digest — rekap mingguan ekosistem bot ke Telegram (RN-049).

Dijalankan workflow cron mingguan (Minggu 12:05 UTC = 19:05 WIB). READ-ONLY
terhadap state-data: workflow ini TIDAK push state apa pun — writer state-data
tetap hanya live+audit+side-bots (disiplin RN-027/RN-047).

Jujur by design: 0 trade mingguan dilaporkan apa adanya, bukan dikosongkan.
Semua angka dalam R-multiple & kesehatan sistem (repo PUBLIC — tanpa saldo).
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import requests

from notify import send_telegram  # RN-074: modul notifikasi bersama

DB_PATH = os.getenv("BOT_STATE_DB", "trading_signals_v4_2.db")
TD_BASE = "https://api.telegram.org"
NOW_UTC = timezone.utc

# RN-093: label mesin pebanding (disalin dari compare_bot.ENGINE_NAMES agar
# digest tidak perlu meng-import compare_bot yang berat di workflow mingguan).
ENGINE_LABELS = {
    "SCALPING": "Mean-Reversion SMA/ATR",
    "INTRADAY": "Breakout Sesi London→NY",
    "SWING": "Turtle Donchian 55/20",
    "SWING2": "Dual MACD H4",
    "INTRADAY2": "Dual MACD M15",
    "SCALPING2": "Dual MACD M5",
    "SCALPING2F": "Dual MACD M5 FIB (champion)",
    "SWING3": "TSMOM H4 30-bar (RN-094)",
}


def now_utc() -> datetime:
    return datetime.now(NOW_UTC)


def _parse_ts(val: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(val).replace("Z", "+00:00"))
    except Exception:
        return None


def _age_hours(val: Optional[str], now: datetime) -> Optional[float]:
    ts = _parse_ts(val) if val else None
    if ts is None:
        return None
    return (now - ts).total_seconds() / 3600.0




def build_digest(conn: sqlite3.Connection, now: Optional[datetime] = None) -> Tuple[str, Dict[str, Any]]:
    """Kembalikan (teks Telegram, ringkasan dict). Murni — tanpa I/O jaringan."""
    now = now or now_utc()
    week_ago = (now - timedelta(days=7)).isoformat()
    stats: Dict[str, Any] = {}

    # --- hasil trade 7 hari (bot utama) ---
    row = conn.execute(
        "SELECT COUNT(*), "
        "COALESCE(SUM(CASE WHEN r_result > 0 THEN 1 ELSE 0 END), 0), "
        "COALESCE(SUM(r_result), 0.0) FROM open_trades "
        "WHERE status!='OPEN' AND r_result IS NOT NULL AND closed_ts >= ?",
        (week_ago,),
    ).fetchone()
    n_wk, n_win, sum_r = int(row[0]), int(row[1]), float(row[2])
    n_open = conn.execute("SELECT COUNT(*) FROM open_trades WHERE status='OPEN'").fetchone()[0]
    stats.update(week_trades=n_wk, week_wins=n_win, week_sum_r=round(sum_r, 2), open_positions=n_open)

    lines = [f"📊 <b>Digest Mingguan Bot</b> | {now.strftime('%Y-%m-%d')}", ""]
    if n_wk:
        wr = 100.0 * n_win / n_wk
        lines.append(f"💼 Trade tertutup 7 hari: <b>{n_wk}</b> | menang {n_win} (WR {wr:.0f}%) | <b>ΣR {sum_r:+.2f}</b>")
    else:
        lines.append("💼 Trade tertutup 7 hari: <b>0</b> — bot selektif / setup belum lolos gate (bukan kerusakan).")
    lines.append(f"🔓 Posisi terbuka: {n_open}")

    # --- varian shadow (A/B riset) ---
    try:
        srows = conn.execute(
            "SELECT strategy, COUNT(*), COALESCE(SUM(CASE WHEN outcome!='OPEN' THEN r_result ELSE 0 END), 0.0) "
            "FROM shadow_signals GROUP BY strategy ORDER BY strategy"
        ).fetchall()
        if srows:
            lines += ["", "🧬 <b>Varian riset (shadow, akumulasi)</b>"]
            for strat, n, s in srows:
                lines.append(f"• {strat}: n={n} | ΣR {float(s):+.2f}")
            lines.append("<i>Adopsi hanya bila PF forward ≥ baseline pada n≥20.</i>")
    except sqlite3.Error:
        pass

    # --- kesehatan sistem ---
    try:
        st = dict(conn.execute("SELECT key, value FROM state").fetchall())
    except sqlite3.Error:
        st = {}
    health_rows = []
    for key, label, max_h in (
        ("last_live_run_ts", "Live tick", 1.0),
        ("last_audit_ts", "Audit", 26.0),
        ("last_cal_ts", "Kalibrasi", 50.0),
        ("last_shadow_ts", "Shadow", 50.0),
    ):
        age = _age_hours(st.get(key), now)
        if age is None:
            mark = "⚪"
            detail = "belum ada data"
        elif age <= max_h:
            mark = "🟢"
            detail = f"{age:.1f} jam lalu"
        else:
            mark = "🟠"
            detail = f"{age:.1f} jam lalu (LEBIH LAMA DARI BIASANYA)"
        health_rows.append(f"{mark} {label}: {detail}")
    lines += ["", "🩺 <b>Kesehatan sistem</b>"] + health_rows

    # --- pebanding (bila DB tersedia di working tree) ---
    cmp_path = os.getenv("COMPARE_STATE_DB", "compare_state.db")
    if os.path.exists(cmp_path):
        try:
            c2 = sqlite3.connect(cmp_path, timeout=30.0)
            crow = c2.execute(
                "SELECT COUNT(*), COALESCE(SUM(CASE WHEN status='CLOSED' AND result_r>0 THEN 1 ELSE 0 END),0), "
                "COALESCE(SUM(CASE WHEN status='CLOSED' THEN result_r ELSE 0 END),0.0) "
                "FROM signals WHERE created_utc >= ?", (week_ago,)
            ).fetchone()
            c2.close()
            if crow and int(crow[0]):
                wr = 100.0 * int(crow[1]) / int(crow[0])
                lines += ["", f"🔵 <b>Pebanding</b> 7 hari: {int(crow[0])} sinyal | menang {int(crow[1])} (WR {wr:.0f}%) | ΣR {float(crow[2]):+.2f}"]
        except sqlite3.Error as e:
            logging.warning("[weekly-digest] DB pebanding tidak terbaca (lewati): %s", e)

    # --- RN-093: rekap per mesin pebanding (mingguan + akumulasi sepanjang umur) ---
    if os.path.exists(cmp_path):
        try:
            c2 = sqlite3.connect(cmp_path, timeout=30.0)
            week_rows = c2.execute(
                "SELECT mode, COUNT(*), "
                "COALESCE(SUM(CASE WHEN status='CLOSED' AND result_r>0 THEN 1 ELSE 0 END),0), "
                "COALESCE(SUM(CASE WHEN status='CLOSED' THEN result_r ELSE 0 END),0.0) "
                "FROM signals WHERE created_utc >= ? GROUP BY mode ORDER BY mode", (week_ago,)
            ).fetchall()
            all_rows = dict(c2.execute(
                "SELECT mode, COALESCE(SUM(CASE WHEN status='CLOSED' THEN result_r ELSE 0 END),0.0) "
                "FROM signals GROUP BY mode"
            ).fetchall())
            c2.close()
            if week_rows or all_rows:
                lines += ["", "🔧 <b>Rekap per mesin pebanding</b>"]
                modes = sorted(set([r[0] for r in week_rows]) | set(all_rows))
                wmap = {r[0]: r for r in week_rows}
                for m in modes:
                    label = ENGINE_LABELS.get(m, m)
                    if m in wmap:
                        _, n, w, s = wmap[m]
                        wr = f" WR {100.0 * int(w) / int(n):.0f}%" if int(n) else ""
                        lines.append(f"• {label}: 7 hari n={int(n)}{wr} ΣR {float(s):+.2f} | total {float(all_rows.get(m, 0.0)):+.2f}R")
                    else:
                        lines.append(f"• {label}: 7 hari n=0 (diam) | total {float(all_rows[m]):+.2f}R")
                lines.append("<i>Pebanding = kaca pembanding, bukan sinyal eksekusi.</i>")
        except sqlite3.Error as e:
            logging.warning("[weekly-digest] rekap per mesin gagal (lewati): %s", e)

    # --- RN-093: jurnal OP Revo Analyst (bila file tersedia di working tree) ---
    revo_path = os.getenv("REVO_JOURNAL_PATH", "analyst_journal.jsonl")
    try:
        if os.path.exists(revo_path):
            entries = []
            with open(revo_path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
            closed = [e for e in entries if e.get("status") != "OPEN"]
            if entries:
                tp = sum(1 for e in closed if e.get("status") == "CLOSED_TP")
                sl = sum(1 for e in closed if e.get("status") == "CLOSED_SL")
                to = sum(1 for e in closed if e.get("status") == "CLOSED_TIMEOUT")
                sum_r = sum(float(e.get("outcome_r", 0.0)) for e in closed)
                lines += ["", "🧠 <b>Revo Analyst (OP pribadi, akumulasi)</b>",
                          f"• n={len(closed)} (TP {tp} / SL {sl} / timeout {to}) | ΣR {sum_r:+.2f} | terbuka {len(entries) - len(closed)}",
                          "<i>Jurnal baru berumur — angka kecil bukan berarti gagal.</i>"]
    except OSError as e:
        logging.warning("[weekly-digest] jurnal Revo tidak terbaca (lewati): %s", e)


    lines += ["", "⚡ Laporan otomatis mingguan — tanpa perlu bertanya."]
    return "\n".join(lines), stats


def main() -> int:
    ap = argparse.ArgumentParser(description="Digest mingguan ekosistem bot")
    ap.add_argument("--mode", default="weekly", choices=["weekly", "dry-run"])
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    if not os.path.exists(DB_PATH):
        logging.error(f"[digest] DB tidak ditemukan: {DB_PATH}")
        return 2
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    try:
        text, stats = build_digest(conn)
    finally:
        conn.close()
    if args.mode == "dry-run":
        print(text)
        print("\n--- STATS ---")
        print(stats)
        return 0
    ok = send_telegram(text)
    logging.info(f"[digest] kirim={'sukses' if ok else 'GAGAL'} | stats={stats}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

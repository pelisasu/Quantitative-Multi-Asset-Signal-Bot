"""RN-090 — notify.py anti-gagal: fallback teks polos + dedup jurnal Revo.

Kontrak: kirim TIDAK pernah raise; bila HTML ditolak Telegram (HTTP 400),
isi pesan tetap sampai lewat teks polos. Jurnal OP tercatat sekali per key
walau pengiriman gagal (jurnal tidak bergantung infra notifikasi).
"""
import io
import json
import os
from unittest import mock

import notify


class _FakeResp:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return json.dumps({"ok": True}).encode()


def _set_env(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")


def test_html_rejected_falls_back_to_plain(monkeypatch):
    _set_env(monkeypatch)
    calls = []

    def fake_urlopen(req, timeout):
        payload = json.loads(req.data.decode())
        calls.append(payload)
        if "parse_mode" in payload:
            raise notify.urllib.error.HTTPError(req.full_url, 400, "Bad Request", {},
                                                io.BytesIO(b'{"ok":false}'))
        return _FakeResp()

    monkeypatch.setattr(notify.urllib.request, "urlopen", fake_urlopen)
    ok = notify.send_telegram("<b>R:R 0.04 < 1.5</b> — uji")
    assert ok is True
    assert len(calls) == 2
    assert "parse_mode" in calls[0] and "parse_mode" not in calls[1]
    assert "<b>" not in calls[1]["text"]


def test_html_ok_no_fallback(monkeypatch):
    _set_env(monkeypatch)
    calls = []

    def fake_urlopen(req, timeout):
        calls.append(json.loads(req.data.decode()))
        return _FakeResp()

    monkeypatch.setattr(notify.urllib.request, "urlopen", fake_urlopen)
    assert notify.send_telegram("<b>halo</b>") is True
    assert len(calls) == 1 and calls[0]["text"] == "<b>halo</b>"


def test_both_attempts_fail_returns_false_nonfatal(monkeypatch):
    _set_env(monkeypatch)

    def fake_urlopen(req, timeout):
        raise notify.urllib.error.HTTPError(req.full_url, 400, "Bad Request", {},
                                            io.BytesIO(b'{"ok":false}'))

    monkeypatch.setattr(notify.urllib.request, "urlopen", fake_urlopen)
    assert notify.send_telegram("<b>apa pun</b>") is False


def test_env_kosong_mode_kering(monkeypatch, capsys):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    assert notify.send_telegram("uji") is False
    assert "uji" in capsys.readouterr().out

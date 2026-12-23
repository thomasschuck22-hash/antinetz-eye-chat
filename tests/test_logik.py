"""Tests der Logik von Eye Chat, ohne Fenster und ohne Ollama-Server.

Start: python3 -m pytest -q   (braucht python3-gi und GTK 3; ohne Bildschirm
mit xvfb-run).
"""
import importlib.util
import os
import pathlib
import tempfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def kc():
    # Eigener, leerer Einstellungsordner: der Test fasst keine echten Dateien an
    os.environ["ANTINETZ_EYE_DIR"] = tempfile.mkdtemp(prefix="eyechat-test-")
    spec = importlib.util.spec_from_file_location("kichat", ROOT / "ki-chat.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ── Einstellungen zusammenfuehren (F20/F39) ──
def test_merge_schreibt_eigene_aenderung(kc):
    disk = {"goose_mode": "auto", "temperature": 0.2}
    known = {"goose_mode": "auto", "temperature": 0.2}
    neu = {"goose_mode": "approve", "temperature": 0.2}
    out, fremd = kc.merge_settings(disk, known, neu)
    assert out["goose_mode"] == "approve"
    assert fremd == []


def test_merge_behaelt_fremde_aenderung(kc):
    # Ein altes Fenster kennt noch "auto"; in der Datei steht inzwischen "approve".
    disk = {"goose_mode": "approve", "num_ctx": 8192}
    known = {"goose_mode": "auto", "num_ctx": 8192}
    neu = {"goose_mode": "auto", "num_ctx": 8192}
    out, fremd = kc.merge_settings(disk, known, neu)
    assert out["goose_mode"] == "approve"
    assert fremd == ["goose_mode"]


def test_merge_force_und_fremde_schluessel(kc):
    disk = {"base_model": "a", "panel_open": True}
    known = {"base_model": "b"}
    neu = {"base_model": "b"}
    out, _ = kc.merge_settings(disk, known, neu, force=("base_model",))
    assert out["base_model"] == "b"
    assert out["panel_open"] is True          # nicht verwaltete Schluessel bleiben


# ── Faehigkeiten aus /api/show ──
def test_capabilities_liste(kc):
    caps = kc.parse_capabilities({"capabilities": ["completion", "tools", "thinking"]})
    assert {"tools", "thinking"} <= caps


def test_capabilities_thinking_objekt(kc):
    assert "thinking" in kc.parse_capabilities(
        {"capabilities": ["completion"], "thinking": {"values": [True, False]}})
    assert "thinking" not in kc.parse_capabilities(
        {"capabilities": ["completion"], "thinking": {"values": [False]}})
    assert kc.parse_capabilities({}) == set()


# ── Tempo und Kontext ──
def test_antwort_werte(kc):
    w = kc.antwort_werte({"eval_count": 120, "eval_duration": 3_000_000_000,
                          "prompt_eval_count": 7000}, 8192)
    assert round(w["tps"]) == 40
    assert abs(w["anteil"] - 7120 / 8192) < 1e-9


def test_antwort_werte_ohne_zahlen(kc):
    w = kc.antwort_werte({}, 8192)
    assert w["tps"] is None and w["anteil"] == 0


# ── Denken im Text, Werkzeugaufrufe im Text ──
def test_split_think_ueber_chunks(kc):
    st = {"in": False}
    g1, c1 = kc.EyeChat._split_think("Hallo <think>ich ", st)
    g2, c2 = kc.EyeChat._split_think("denke</think> Welt", st)
    assert (g1 + g2, c1 + c2) == ("ich denke", "Hallo  Welt")


def test_lies_tool_calls(kc):
    text = 'Ok <tool_call>{"name": "dateien", "arguments": {"aktion": "liste"}}</tool_call>'
    rest, calls = kc.EyeChat._lies_tool_calls(text)
    assert calls and calls[0]["function"]["name"] == "dateien"
    assert "tool_call" not in rest


# ── Hilfsfunktionen ──
def test_normalize_url(kc):
    assert kc.normalize_url(" abc.trycloudflare.com/ ") == "https://abc.trycloudflare.com"
    assert kc.normalize_url("http://127.0.0.1:11434") == "http://127.0.0.1:11434"


def test_infer_host_type(kc):
    assert kc.infer_host_type("http://127.0.0.1:11434") == "local"
    assert kc.infer_host_type("https://x.trycloudflare.com") == "cloudflare"


def test_app_id_je_ordner(kc):
    a, b = kc.app_id("/tmp/a"), kc.app_id("/tmp/b")
    assert a != b and a.startswith("de.antinetz.EyeChat.i")

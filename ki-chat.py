#!/usr/bin/env python3
"""AnTiNeTz Eye Chat – Augenfoermiges Chat-Fenster fuer den KI-Agenten.

GTK3-Fenster in Augenform mit konzentrischen Iris-Kreisen,
Schwarz-Rot-Theme, Ollama-Streaming-Chat und allen Agenten-Funktionen
als Dropdown/Multiple-Choice UI.
"""
import hashlib
import html
import json
import math
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import urllib.error
from datetime import datetime
from pathlib import Path

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gtk, Gdk, GLib, Gio, Pango
import cairo

# ── Pfade & Konstanten ───────────────────────────────────────────
# Standard: Konfigurationsdateien liegen neben diesem Skript (SYS),
# Aufnahmen im Ordner darueber (BASE/aufnahmen). Beides per Umgebungs-
# variable ueberschreibbar, z. B. fuer eine Testinstanz:
#   ANTINETZ_EYE_DIR=/pfad/zu/system  ANTINETZ_EYE_BASE=/pfad/zu/basis
SYS = Path(os.environ.get("ANTINETZ_EYE_DIR")
           or Path(__file__).resolve().parent).expanduser()
BASE = Path(os.environ.get("ANTINETZ_EYE_BASE") or SYS.parent).expanduser()
SETTINGS = SYS / "einstellungen.json"
SCOPE = SYS / "scope.txt"
MODELFILE = SYS / "Modelfile"
REGELN = SYS / "regeln.txt"
WERKZEUGE = SYS / "werkzeuge.txt"
OLLAMA_DEFAULT = "http://127.0.0.1:11434"

# ── Maussteuerung als Werkzeug fuer den Chat (Ollama tool calling) ──
MAUS_AKTIONEN = ("move", "click", "rightclick", "doubleclick", "type", "key",
                 "scroll", "getpos", "getscreen", "windowlist", "windowfocus",
                 "wait")
MAUS_TOOL = {
    "type": "function",
    "function": {
        "name": "maus",
        "description": (
            "Steuert Maus und Tastatur auf dem Desktop des Nutzers (xdotool). "
            "Nutze es, wenn der Nutzer dich bittet, etwas am Bildschirm zu tun. "
            "Ermittle Koordinaten vorher mit getscreen, getpos oder windowlist; "
            "rate keine Positionen. Eine Aktion pro Aufruf. Aktionen: "
            "move/click/rightclick/doubleclick (x, y; bei Klicks optional), "
            "type (text), key (text, z. B. 'Return' oder 'ctrl+c'), "
            "scroll (richtung up/down, schritte), getpos, getscreen, "
            "windowlist, windowfocus (titel), wait (sekunden, max. 10)."),
        "parameters": {
            "type": "object",
            "properties": {
                "aktion": {"type": "string", "enum": list(MAUS_AKTIONEN)},
                "x": {"type": "integer"},
                "y": {"type": "integer"},
                "text": {"type": "string"},
                "richtung": {"type": "string", "enum": ["up", "down"]},
                "schritte": {"type": "integer"},
                "titel": {"type": "string"},
                "sekunden": {"type": "number"},
            },
            "required": ["aktion"],
        },
    },
}
MAUS_MAX_SCHRITTE = 15     # Werkzeug-Runden pro Nachricht

# ── Datei-Werkzeug fuer den Chat: nur im eigenen Home-Ordner, nie loeschen ──
DATEI_TOOL = {
    "type": "function",
    "function": {
        "name": "dateien",
        "description": (
            "Ordnet Dateien im Home-Ordner des Nutzers. Aktionen: "
            "liste (pfad) zeigt den Inhalt eines Ordners mit Dateityp und Groesse; "
            "ordner (pfad) legt einen Ordner an; "
            "verschiebe (verschiebungen: Liste von {quelle, ziel}) verschiebt Dateien. "
            "ziel ist ein Ordner (Datei kommt hinein) oder ein voller neuer Pfad. "
            "Schau dir einen Ordner immer erst mit liste an, bevor du verschiebst, und "
            "verschiebe alle Dateien einer Aufgabe in EINEM verschiebe-Aufruf. "
            "Pfade duerfen mit ~/ beginnen. Loeschen ist nicht moeglich; vorhandene "
            "Dateien werden nie ueberschrieben."),
        "parameters": {
            "type": "object",
            "properties": {
                "aktion": {"type": "string", "enum": ["liste", "ordner", "verschiebe"]},
                "pfad": {"type": "string"},
                "verschiebungen": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"quelle": {"type": "string"},
                                       "ziel": {"type": "string"}},
                        "required": ["quelle", "ziel"],
                    },
                },
            },
            "required": ["aktion"],
        },
    },
}
DATEI_MAX_LISTE = 200
DATEI_MAX_VERSCHIEBUNGEN = 300


def xdg_ordner():
    """Die Benutzerordner (Bilder, Dokumente ...) aus ~/.config/user-dirs.dirs."""
    home = Path.home()
    out = {}
    try:
        for line in (home / ".config/user-dirs.dirs").read_text().splitlines():
            m = re.match(r'XDG_(\w+)_DIR="(.*)"', line.strip())
            if m:
                out[m.group(1).lower()] = Path(m.group(2).replace("$HOME", str(home)))
    except OSError:
        pass
    return out


def home_pfad(text):
    """Pfad aus der Werkzeug-Eingabe aufloesen; nur innerhalb von ~ und ohne
    versteckte Eintraege (z. B. ~/.ssh, ~/.config). Sonst ValueError."""
    home = Path.home().resolve()
    text = str(text or "").strip()
    if not text:
        raise ValueError("Pfad fehlt")
    p = Path(text).expanduser()
    if not p.is_absolute():
        p = home / p
    p = Path(os.path.normpath(p))
    try:
        rel = p.relative_to(home)
    except ValueError:
        raise ValueError(f"{p} liegt ausserhalb des Home-Ordners")
    if any(part.startswith(".") for part in rel.parts):
        raise ValueError(f"{p}: versteckte Ordner/Dateien sind gesperrt")
    # Symlinks duerfen nicht aus ~ herausfuehren
    real = p.resolve()
    if real != home and home not in real.parents:
        raise ValueError(f"{p} zeigt ausserhalb des Home-Ordners")
    return p
# Modellquellen: Lokal, Colab-Tunnel, Cloudflare-Tunnel (Anzeigename)
HOST_TYPES = (("local", "Lokal"), ("colab", "Colab GPU"),
              ("cloudflare", "Cloudflare Tunnel"))
AGENT_MODEL = "ki-agent"
# Manche Tunnel (Cloudflare) weisen den Standard-User-Agent von urllib ab
# Versionsnummer: fortlaufend 1.0, 1.1, 1.2 ... (siehe CHANGELOG.md)
VERSION = "1.6"

HTTP_HEADERS = {"User-Agent": "Mozilla/5.0 (AnTiNeTz Eye Chat)"}
REC_DIR = BASE / "aufnahmen"
GEDANKEN_DIR = BASE / "gedanken"          # gespeicherte Gedankenverlaeufe
KEEPALIVE_DEFAULT = 120                   # Sekunden zwischen zwei Lebenszeichen
# Zusaetzlicher Suchordner fuer "▶ Letzte": Einstellung "aufnahme_pfad"
DEFAULT_ZIEL = Path.home() / "Videos"

W, H = 1100, 650
CX, CY = W // 2, H // 2

# Layout: Griffleiste oben am Auge + ein-/ausrollbares Ausgabe-Panel darunter
EYE_TOP = int(H / 2 - 0.75 * (H / 2 - H * 0.06))   # oberster Punkt der Kontur (~110)
EYE_BOTTOM = H - EYE_TOP                            # unterster Punkt (~540)
DRAG_H = 19                                         # 0,5 cm Griffleiste
GRIP_W = 340
GRIP_Y = EYE_TOP - DRAG_H + 4                       # leicht ins Auge ueberlappend
PANEL_W = 780
PANEL_Y = EYE_BOTTOM + 8
PANEL_BODY_H = 260

# ── Hilfsfunktionen ──────────────────────────────────────────────
def load_settings():
    try:
        return json.loads(SETTINGS.read_text())
    except Exception:
        return {}

def save_settings(s):
    SETTINGS.write_text(json.dumps(s, indent=2, ensure_ascii=False))

def _ollama_host():
    try:
        s = json.loads(SETTINGS.read_text())
        return s.get("ollama_host", OLLAMA_DEFAULT).rstrip("/")
    except Exception:
        return OLLAMA_DEFAULT

def get_models(host=None):
    h = host or _ollama_host()
    try:
        req = urllib.request.Request(f"{h}/api/tags", headers=HTTP_HEADERS)
        with urllib.request.urlopen(req, timeout=5) as r:
            data = json.loads(r.read())
            return sorted(m["name"] for m in data.get("models", []))
    except Exception:
        return []

def ollama_ok(host=None):
    h = host or _ollama_host()
    try:
        req = urllib.request.Request(f"{h}/api/version", headers=HTTP_HEADERS)
        urllib.request.urlopen(req, timeout=3)
        return True
    except Exception:
        return False

def normalize_url(url):
    """Tunnel-URL saeubern; fehlendes Schema -> https://."""
    url = (url or "").strip().rstrip("/")
    if url and not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    return url

def infer_host_type(host):
    """Host-Typ fuer alte Einstellungen ohne host_type erraten."""
    host = (host or OLLAMA_DEFAULT).rstrip("/")
    if host == OLLAMA_DEFAULT:
        return "local"
    if "trycloudflare.com" in host or "cloudflare" in host:
        return "cloudflare"
    return "colab"

# ── Einstellungen zusammenfuehren, Modellfaehigkeiten, Laufzeitwerte ──
MODUS_NAMEN = {"auto": "Autonom", "approve": "Freigabe",
               "smart_approve": "Smart", "chat": "Nur Chat"}


def merge_settings(disk, known, neu, force=()):
    """Nur Felder schreiben, die in DIESEM Fenster geaendert wurden.

    disk:  aktueller Inhalt von einstellungen.json
    known: Stand, den das Fenster zuletzt geladen oder gespeichert hat
    neu:   Werte aus den Feldern des Fensters
    force: Schluessel, die immer geschrieben werden (z. B. nach Hostwechsel)
    Liefert (zu_speichern, fremd). fremd = Schluessel, die inzwischen
    anderswo geaendert wurden und erhalten bleiben."""
    out = dict(disk)
    fremd = []
    for key, wert in neu.items():
        if key in force or wert != known.get(key):
            out[key] = wert
        elif key in disk and disk.get(key) != wert:
            fremd.append(key)
    return out, fremd


def parse_capabilities(show):
    """Faehigkeiten aus der Antwort von /api/show (thinking, tools, vision …)."""
    caps = {str(c) for c in (show.get("capabilities") or [])}
    th = show.get("thinking")
    if isinstance(th, dict):
        werte = th.get("values") or []
        if any(v not in (False, None, "off", "none") for v in werte):
            caps.add("thinking")
    return caps


def model_capabilities(host, model):
    """Fragt Ollama, was das Modell kann. None, wenn die Abfrage scheitert."""
    try:
        req = urllib.request.Request(
            f"{host.rstrip('/')}/api/show",
            data=json.dumps({"model": model}).encode(),
            headers={"Content-Type": "application/json", **HTTP_HEADERS})
        with urllib.request.urlopen(req, timeout=8) as r:
            return parse_capabilities(json.loads(r.read()))
    except Exception:
        return None


def antwort_werte(chunk, num_ctx):
    """Tempo und Kontextanteil aus der letzten Stream-Meldung (done=true)."""
    ev = int(chunk.get("eval_count") or 0)
    dauer = int(chunk.get("eval_duration") or 0)          # Nanosekunden
    prompt = int(chunk.get("prompt_eval_count") or 0)
    tps = ev / (dauer / 1e9) if dauer > 0 and ev else None
    anteil = (prompt + ev) / num_ctx if num_ctx else None
    return {"tokens": ev, "prompt": prompt, "tps": tps, "anteil": anteil}


def app_id(sys_dir=None):
    """Eindeutige Kennung je Installationsordner: ein Eye Chat pro Ordner."""
    pfad = str(Path(sys_dir or SYS).expanduser().resolve())
    return "de.antinetz.EyeChat.i" + hashlib.sha1(pfad.encode()).hexdigest()[:12]


def goose_running():
    try:
        return subprocess.run(
            ["pgrep", "-f", "goose"], capture_output=True
        ).returncode == 0
    except Exception:
        return False

def letzte_aufnahme():
    newest = None
    ziel = Path(load_settings().get("aufnahme_pfad") or DEFAULT_ZIEL).expanduser()
    for d in (REC_DIR, ziel):
        if d.exists():
            for f in d.glob("*.ogv"):
                if newest is None or f.stat().st_mtime > newest.stat().st_mtime:
                    newest = f
    return newest

def transcribe_audio(audio_path):
    settings = load_settings()
    model_path = Path(settings.get("speech_model_path", "")).expanduser()
    whisper = shutil.which("whisper-cli") or shutil.which("whisper-cpp")
    if not whisper:
        raise RuntimeError(
            "whisper.cpp fehlt. Installiere whisper-cli und waehle im Reiter "
            "'Sprache' eine lokale GGML-Modell-Datei aus."
        )
    if not model_path.is_file():
        raise RuntimeError(
            "Kein lokales Whisper-Modell konfiguriert. Waehle im "
            "Einstellungsprogramm unter 'Sprache' eine GGML-Modell-Datei aus."
        )

    try:
        result = subprocess.run(
            [whisper, "-m", str(model_path), "-f", str(audio_path),
             "-l", "de", "-nt", "-np"],
            capture_output=True, text=True, timeout=180,
        )
    except subprocess.TimeoutExpired as e:
        raise RuntimeError(
            "Die lokale Transkription ueberschritt das Zeitlimit von 180 Sekunden."
        ) from e
    if result.returncode:
        detail = result.stderr.strip()[-500:]
        raise RuntimeError(detail or f"whisper.cpp endete mit Status {result.returncode}.")
    text = result.stdout.strip()
    if not text:
        raise RuntimeError("Es wurde kein Sprachtext erkannt.")
    return text

# ── CSS Theme ────────────────────────────────────────────────────
CSS = b"""
/* Innere Widgets */
.eye-header { padding: 4px 8px; }
.eye-title {
    color: #e63946; font-size: 18px; font-weight: 800;
    letter-spacing: 4px;
}
.eye-sub { color: #888888; font-size: 10px; }

.ctrl-row { padding: 2px 4px; }

.chat-view {
    background-color: #0d0d0d;
    color: #e0e0e0;
    font-family: monospace;
    font-size: 11px;
    padding: 8px;
    border: none;
}
.chat-view text { background-color: #0d0d0d; color: #e0e0e0; }

.eye-entry {
    background-color: #1a1a1a;
    color: #e0e0e0;
    border: 1px solid #444444;
    border-radius: 18px;
    padding: 8px 16px;
    font-size: 12px;
    caret-color: #e63946;
}
.eye-entry:focus { border-color: #e63946; box-shadow: inset 0 0 0 1px #e63946; }

.eye-btn {
    background: #e63946;
    color: #ffffff;
    border: none;
    border-radius: 4px;
    padding: 4px 14px;
    font-weight: 700;
    font-size: 11px;
    min-height: 28px;
}
.eye-btn:hover { background: #ff4d5a; }
.eye-btn:active { background: #c0303c; }

.eye-btn-flat {
    background: transparent;
    color: #888888;
    border: 1px solid #333333;
    border-radius: 4px;
    padding: 2px 8px;
    font-size: 10px;
    min-height: 24px;
}
.eye-btn-flat:hover { color: #e63946; border-color: #e63946; }

.eye-combo {
    background-color: #1a1a1a;
    color: #e0e0e0;
    border: 1px solid #333333;
    border-radius: 3px;
    padding: 2px 6px;
    font-size: 10px;
    min-height: 24px;
}
.eye-combo * { color: #e0e0e0; background: #1a1a1a; }

.eye-switch slider {
    min-width: 16px; min-height: 16px;
    border-radius: 8px; background: #444444;
}
.eye-switch trough {
    min-width: 36px; min-height: 18px;
    border-radius: 9px; background: #2a2a2a;
    border: 1px solid #333333;
}
.eye-switch:checked trough { background: #e63946; }
.eye-switch:checked slider { background: #ffffff; }

.eye-label { color: #aaaaaa; font-size: 10px; }
.modus-ok { color: #aaaaaa; font-size: 10px; }
.modus-auto { color: #e63946; font-size: 10px; font-weight: bold; }
.eye-label-dim { color: #666666; font-size: 9px; }
.status-on { color: #2ecc71; font-weight: 700; font-size: 10px; }
.status-off { color: #e63946; font-weight: 700; font-size: 10px; }

.rec-btn {
    background: #cc0000; color: #ffffff;
    border: none; border-radius: 4px;
    padding: 2px 10px; font-weight: 700;
    font-size: 10px; min-height: 24px;
}
.rec-btn:hover { background: #ff1a1a; }
.rec-pause {
    background: #333333; color: #e0e0e0;
    border: none; border-radius: 4px;
    padding: 2px 8px; font-size: 10px; min-height: 24px;
}
.rec-stop {
    background: #333333; color: #e0e0e0;
    border: none; border-radius: 4px;
    padding: 2px 8px; font-size: 10px; min-height: 24px;
}
.rec-timer { color: #e63946; font-family: monospace; font-size: 10px; }

.close-btn {
    background: transparent; color: #666666;
    border: none; padding: 0; font-size: 16px;
    min-width: 24px; min-height: 24px;
}
.close-btn:hover { color: #e63946; }
.min-btn { font-weight: 700; }

.grip-label { color: #e63946; font-size: 9px; letter-spacing: 2px; }

.panel-bar {
    background: transparent; color: #e63946;
    border: none; padding: 2px 8px;
    font-size: 10px; font-weight: 700;
    min-height: 22px;
}
.panel-bar:hover { color: #ffffff; }

.eye-btn-flat:checked { color: #e63946; border-color: #e63946; background: #1f0d10; }

.gedanken-win { background-color: #0a0a0a; }
.gedanken-win label { color: #aaaaaa; }
.gedanken-titel { color: #e63946; font-weight: 700; font-size: 12px; letter-spacing: 2px; }
.gedanken-win checkbutton label { color: #aaaaaa; font-size: 10px; }
"""

# ── Seitenfenster: Gedankenverlauf ───────────────────────────────
class GedankenFenster(Gtk.Window):
    """Zeigt live, was das Modell denkt (Ollama-Feld "thinking" bzw.
    <think>-Bloecke), welche Werkzeuge es aufruft und was zurueckkommt."""

    MAX_ZEICHEN = 400_000      # aeltere Eintraege werden danach abgeschnitten

    def __init__(self, haupt):
        super().__init__(title="AnTiNeTz – Gedankenverlauf")
        self.haupt = haupt
        self.set_transient_for(haupt)
        self.set_destroy_with_parent(True)
        self.set_default_size(440, 720)
        self.get_style_context().add_class("gedanken-win")
        self.connect("delete-event", self._on_delete)
        self._denkt = False
        self._gedacht = False
        self._leer_gemeldet = False

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        for m in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{m}")(8)
        self.add(box)

        titel = Gtk.Label(label="GEDANKENVERLAUF", xalign=0)
        titel.get_style_context().add_class("gedanken-titel")
        box.pack_start(titel, False, False, 0)
        info = Gtk.Label(
            label="💭 Denkschritte  ·  → Werkzeugaufruf  ·  ← Ergebnis", xalign=0)
        info.get_style_context().add_class("eye-label-dim")
        box.pack_start(info, False, False, 0)

        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.buf = Gtk.TextBuffer()
        self.view = Gtk.TextView(buffer=self.buf)
        self.view.set_editable(False)
        self.view.set_cursor_visible(False)
        self.view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.view.get_style_context().add_class("chat-view")
        sw.add(self.view)
        box.pack_start(sw, True, True, 0)
        self.tags = {
            "kopf": self.buf.create_tag(None, foreground="#e63946",
                                        weight=Pango.Weight.BOLD),
            "frage": self.buf.create_tag(None, foreground="#e0e0e0"),
            "denken": self.buf.create_tag(None, foreground="#b39ddb",
                                          style=Pango.Style.ITALIC),
            "werkzeug": self.buf.create_tag(None, foreground="#ffb74d",
                                            family="monospace"),
            "ergebnis": self.buf.create_tag(None, foreground="#81c784",
                                            family="monospace"),
            "hinweis": self.buf.create_tag(None, foreground="#777777",
                                           style=Pango.Style.ITALIC),
        }

        leiste = Gtk.Box(spacing=6)
        self.chk_folgen = Gtk.CheckButton(label="Mitlaufen")
        self.chk_folgen.set_active(True)
        self.chk_folgen.set_tooltip_text("Automatisch zum neuesten Eintrag scrollen")
        leiste.pack_start(self.chk_folgen, False, False, 0)
        for text, cb, tip in (
                ("Leeren", self._leeren, "Gedankenverlauf löschen"),
                ("💾 Speichern", self._speichern,
                 f"Als Textdatei in {GEDANKEN_DIR} speichern")):
            b = Gtk.Button(label=text)
            b.get_style_context().add_class("eye-btn-flat")
            b.set_tooltip_text(tip)
            b.connect("clicked", cb)
            leiste.pack_end(b, False, False, 0)
        box.pack_start(leiste, False, False, 0)
        box.show_all()

        self.hinweis("Bereit. Neue Fragen aus Eye Chat erscheinen hier mit allen "
                     "Denkschritten des Modells.")

    # Fenster schliessen = nur ausblenden, Knopf im Auge zuruecksetzen
    def _on_delete(self, *args):
        self.hide()
        self.haupt.btn_gedanken.set_active(False)
        return True

    def platzieren(self):
        """Links neben das Auge setzen, sonst rechts daneben."""
        x, y = self.haupt.get_position()
        w, _ = self.get_size()
        mon = self.haupt.get_screen().get_display().get_monitor_at_window(
            self.haupt.get_window()) if self.haupt.get_window() else None
        links = mon.get_geometry().x if mon else 0
        nx = x - w - 10
        if nx < links:
            nx = x + self.haupt.get_allocated_width() + 10
        self.move(max(0, nx), max(0, y + 60))

    # ── Eintraege ──
    def _ins(self, text, tag):
        self.buf.insert_with_tags(self.buf.get_end_iter(), text, self.tags[tag])
        if self.buf.get_char_count() > self.MAX_ZEICHEN:
            start = self.buf.get_start_iter()
            cut = self.buf.get_iter_at_offset(self.MAX_ZEICHEN // 4)
            self.buf.delete(start, cut)
        if self.chk_folgen.get_active():
            adj = self.view.get_parent().get_vadjustment()
            GLib.idle_add(lambda: adj.set_value(adj.get_upper()))
        return False

    def runde(self, frage, modell, werkzeuge, denken_an):
        self.ende_denken()
        self._gedacht = False
        self._leer_gemeldet = not denken_an     # Hinweis nur einmal pro Frage
        zeit = datetime.now().strftime("%H:%M:%S")
        kurz = frage if len(frage) <= 300 else frage[:300] + " …"
        extra = f" · Werkzeuge: {', '.join(werkzeuge)}" if werkzeuge else ""
        self._ins(f"\n── {zeit} · {modell}{extra} ──\n", "kopf")
        self._ins(f"Frage: {kurz}\n", "frage")
        if not denken_an:
            self._ins("(Denkmodus aus – nur Werkzeugschritte)\n", "hinweis")
        return False

    def denken(self, text):
        if not text:
            return False
        if not self._denkt:
            self._ins("💭 ", "denken")
            self._denkt = True
            self._gedacht = True
        self._ins(text, "denken")
        return False

    def ende_denken(self):
        if self._denkt:
            self._ins("\n", "denken")
            self._denkt = False
        return False

    def werkzeug(self, name, args):
        self.ende_denken()
        try:
            a = json.dumps(args, ensure_ascii=False)
        except (TypeError, ValueError):
            a = str(args)
        if len(a) > 600:
            a = a[:600] + " …"
        self._ins(f"→ {name} {a}\n", "werkzeug")
        return False

    def ergebnis(self, text):
        t = str(text)
        if len(t) > 800:
            t = t[:800] + " …"
        self._ins(f"← {t}\n", "ergebnis")
        return False

    def hinweis(self, text):
        self.ende_denken()
        self._ins(f"{text}\n", "hinweis")
        return False

    def runde_ende(self):
        self.ende_denken()
        if not self._gedacht and not self._leer_gemeldet:
            self._leer_gemeldet = True
            self._ins("(keine Denkschritte geliefert – Modell ohne Denkmodus "
                      "oder Denken abgeschaltet)\n", "hinweis")
        return False

    def _leeren(self, *args):
        self.buf.set_text("")
        self._denkt = False

    def _speichern(self, *args):
        text = self.buf.get_text(self.buf.get_start_iter(),
                                 self.buf.get_end_iter(), False)
        try:
            GEDANKEN_DIR.mkdir(parents=True, exist_ok=True)
            ziel = GEDANKEN_DIR / datetime.now().strftime(
                "gedanken-%Y-%m-%d_%H-%M-%S.txt")
            ziel.write_text(text)
            self.hinweis(f"Gespeichert: {ziel}")
        except OSError as e:
            self.hinweis(f"Speichern fehlgeschlagen: {e}")


# ── Eye Chat Window ──────────────────────────────────────────────
class EyeChat(Gtk.Window):

    def __init__(self):
        super().__init__()
        self.set_title("AnTiNeTz Eye Chat")
        self.set_default_size(W, H)
        self.set_resizable(False)
        self.set_decorated(False)
        self.set_app_paintable(True)

        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual:
            self.set_visual(visual)

        self.settings = load_settings()
        self.panel_open = bool(self.settings.get("panel_open", True))
        self.panel_unread = False
        self.chat_history = []
        self.responding = False
        self.pulse_phase = 0.0
        self.recorder_pid = None
        self.rec_file = None
        self.rec_start = None
        self.rec_paused = False
        self.rec_offset = 0.0
        self.timer_id = None
        self.voice_proc = None
        self.voice_file = None
        self.voice_busy = False
        self._status_busy = False
        self._host_ok = None
        self._think_on = False
        self._ka_timer = None
        self._ka_busy = False
        self._ka_last_ok = None
        self._sleep_fd = None
        self._caps = {}              # (host, modell) -> Faehigkeiten laut Ollama
        self._model_caps = None
        self._denk_hinweis = False
        self._ktx_gewarnt = False
        self._letzte_werte = None
        self._modus_guard = False

        self._apply_css()
        self._build_ui()
        self.gedanken = GedankenFenster(self)

        self.connect("draw", self._on_draw)
        self.connect("realize", self._on_realize)
        self.connect("destroy", self._cleanup_voice)
        self.connect("destroy", lambda *a: self._keepalive_stop(quiet=True))
        self.connect("size-allocate", lambda *a: GLib.idle_add(self._update_shape))
        GLib.timeout_add(60, self._pulse_tick)
        GLib.timeout_add_seconds(5, self._refresh_status)
        # Statuspunkte sofort fuellen, nicht erst nach 5 s
        GLib.idle_add(lambda: self._refresh_status() and False)
        self.show_all()
        self._sync_panel()
        GLib.idle_add(self._position_right)
        # Zustand der beiden Schalter aus dem letzten Lauf wiederherstellen
        if self.settings.get("gedanken_fenster"):
            GLib.timeout_add(400, lambda: self.btn_gedanken.set_active(True) and False)
        if self.settings.get("keepalive_enabled"):
            self.btn_wach.set_active(True)
        self._update_modus_label()
        gm = self.settings.get("goose_mode", "approve")
        if gm != "approve":
            self._append_sys(
                f"⚠ Gespeicherter Modus ist „{MODUS_NAMEN.get(gm, gm)}“, nicht "
                "„Freigabe“. Werkzeuge und Goose fragen dann nicht vor jeder Aktion.")

    # ── CSS ──
    def _apply_css(self):
        prov = Gtk.CssProvider()
        prov.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), prov,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

    # ── UI aufbauen ──
    def _build_ui(self):
        overlay = Gtk.Overlay()
        self.add(overlay)

        # Zeichenflaeche bestimmt die Fenstergroesse (Auge + Panel darunter)
        self.drawing = Gtk.DrawingArea()
        self.drawing.set_size_request(W, H)
        overlay.add(self.drawing)

        # Inhalt im Auge: feste Hoehe, unabhaengig vom Panel darunter
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        content.set_valign(Gtk.Align.START)
        content.set_margin_top(135)
        content.set_margin_start(50)
        content.set_margin_end(50)
        # Unterkante ~y 508: darunter wird die Kontur zu schmal fuer den Footer
        content.set_size_request(-1, H - 135 - 142)
        overlay.add_overlay(content)

        def row(widget, hm):
            box = Gtk.Box()
            box.set_margin_start(hm)
            box.set_margin_end(hm)
            box.pack_start(widget, True, True, 0)
            return box

        # Margins folgen der Augen-Bezier: 15px Padding innerhalb der Kontur
        content.pack_start(row(self._build_header(), 285), False, False, 0)
        content.pack_start(row(self._build_status(), 235), False, False, 0)
        content.pack_start(row(self._build_controls(), 155), False, False, 0)
        content.pack_start(row(self._build_toggles(), 100), False, False, 0)
        # Mitte bleibt frei: dort sieht man die Iris; der Chat liegt im Panel unten
        content.pack_start(Gtk.Box(), True, True, 0)
        content.pack_start(row(self._build_input(), 135), False, False, 0)
        content.pack_start(row(self._build_recording(), 170), False, False, 0)
        content.pack_start(row(self._build_footer(), 235), False, False, 0)

        self.grip = self._build_grip()
        overlay.add_overlay(self.grip)
        self.panel = self._build_panel()
        overlay.add_overlay(self.panel)

    # ── Griffleiste oben (0,5 cm) zum Verschieben ──
    def _build_grip(self):
        grip = Gtk.EventBox()
        grip.set_visible_window(False)
        grip.set_size_request(GRIP_W, DRAG_H)
        grip.set_halign(Gtk.Align.CENTER)
        grip.set_valign(Gtk.Align.START)
        grip.set_margin_top(GRIP_Y)
        grip.set_tooltip_text("Hier ziehen, um das Auge zu verschieben")
        grip.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        grip.connect("button-press-event", self._on_header_press)
        lbl = Gtk.Label(label="• • •   ZIEHEN   • • •")
        lbl.get_style_context().add_class("grip-label")
        grip.add(lbl)
        return grip

    # ── Ausgabe-Panel unter dem Auge (ein-/ausrollbar) ──
    def _build_panel(self):
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        panel.set_halign(Gtk.Align.CENTER)
        panel.set_valign(Gtk.Align.START)
        panel.set_margin_top(PANEL_Y)
        panel.set_size_request(PANEL_W, -1)

        self.btn_panel = Gtk.Button()
        self.btn_panel.set_relief(Gtk.ReliefStyle.NONE)
        self.btn_panel.get_style_context().add_class("panel-bar")
        self.btn_panel.set_tooltip_text("Chatausgabe und Meldungen ein-/ausrollen")
        self.btn_panel.connect("clicked", self._toggle_panel)
        panel.pack_start(self.btn_panel, False, False, 0)

        self.panel_body = self._build_chat()
        self.panel_body.set_size_request(PANEL_W - 24, PANEL_BODY_H)
        self.panel_body.set_margin_start(12)
        self.panel_body.set_margin_end(12)
        self.panel_body.set_margin_bottom(10)
        panel.pack_start(self.panel_body, True, True, 0)
        return panel

    def _total_height(self):
        if not hasattr(self, "panel"):
            return H
        _, nat = self.panel.get_preferred_height()   # enthaelt margin_top (PANEL_Y)
        return max(H, nat + 4)

    def _update_panel_label(self):
        if self.panel_open:
            self.btn_panel.set_label("▲   Ausgabe & Meldungen einrollen")
        else:
            hint = "   ● neu" if self.panel_unread else ""
            self.btn_panel.set_label("▼   Ausgabe & Meldungen ausrollen" + hint)

    def _sync_panel(self):
        if not hasattr(self, "panel_body"):
            return
        self.panel_body.set_visible(self.panel_open)
        if self.panel_open:
            self.panel_unread = False
        self._update_panel_label()
        th = self._total_height()
        self.drawing.set_size_request(W, th)
        self.resize(W, th)
        self.queue_draw()
        GLib.idle_add(self._update_shape)

    def _toggle_panel(self, *args):
        self.panel_open = not self.panel_open
        s = load_settings()
        s["panel_open"] = self.panel_open
        save_settings(s)
        self.settings["panel_open"] = self.panel_open
        self._sync_panel()
        if self.panel_open:
            self._scroll_down()

    # ── Header ──
    def _build_header(self):
        hbox = Gtk.Box(spacing=8)
        hbox.get_style_context().add_class("eye-header")
        hbox.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        hbox.set_tooltip_text("Zum Verschieben den Kopfbereich ziehen")
        hbox.connect("button-press-event", self._on_header_press)

        title = Gtk.Label(label="ANTINETZ")
        title.get_style_context().add_class("eye-title")
        hbox.pack_start(title, False, False, 0)

        sub = Gtk.Label(label="EYE CHAT")
        sub.get_style_context().add_class("eye-sub")
        sub.set_valign(Gtk.Align.END)
        sub.set_margin_bottom(2)
        hbox.pack_start(sub, False, False, 0)

        close = Gtk.Button(label="✕")
        close.get_style_context().add_class("close-btn")
        close.set_relief(Gtk.ReliefStyle.NONE)
        close.connect("clicked", lambda *a: self.destroy())
        hbox.pack_end(close, False, False, 0)

        mini = Gtk.Button(label="_")
        mini.get_style_context().add_class("close-btn")
        mini.get_style_context().add_class("min-btn")
        mini.set_relief(Gtk.ReliefStyle.NONE)
        mini.set_tooltip_text("Minimieren")
        mini.connect("clicked", lambda *a: self.iconify())
        hbox.pack_end(mini, False, False, 0)

        return hbox

    # ── Status ──
    def _build_status(self):
        hbox = Gtk.Box(spacing=12)
        hbox.set_halign(Gtk.Align.CENTER)
        hbox.get_style_context().add_class("ctrl-row")

        self.lbl_ollama = Gtk.Label()
        self.lbl_goose = Gtk.Label()

        for lbl, text in [(self.lbl_ollama, "Ollama"), (self.lbl_goose, "Agent")]:
            box = Gtk.Box(spacing=3)
            name = Gtk.Label(label=text)
            name.get_style_context().add_class("eye-label")
            box.pack_start(name, False, False, 0)
            box.pack_start(lbl, False, False, 0)
            box.set_tooltip_text(
                "Ollama-Server des gewählten Hosts erreichbar" if text == "Ollama"
                else "Goose-Agent läuft (Aufgaben mit „🤖 Agent“ übergeben)")
            hbox.pack_start(box, False, False, 0)

        self.btn_gedanken = Gtk.ToggleButton(label="🧠 Gedanken")
        self.btn_gedanken.get_style_context().add_class("eye-btn-flat")
        self.btn_gedanken.set_tooltip_text(
            "Seitenfenster mit dem Gedankenverlauf der KI: Denkschritte, "
            "Werkzeugaufrufe und Ergebnisse live. Schaltet den Denkmodus "
            "des Modells ein (qwen3, deepseek-r1 …).")
        self.btn_gedanken.connect("toggled", self._on_gedanken_toggled)
        hbox.pack_start(self.btn_gedanken, False, False, 0)

        self.btn_wach = Gtk.ToggleButton(label="⏰ Wach halten")
        self.btn_wach.get_style_context().add_class("eye-btn-flat")
        self.btn_wach.set_tooltip_text(
            "Verbindung halten: schickt in Abständen ein Lebenszeichen an den "
            "Ollama-Server (Modell bleibt geladen) und verhindert, dass der PC "
            "in den Standby geht, solange Eye Chat läuft.")
        self.btn_wach.connect("toggled", self._on_wach_toggled)
        hbox.pack_start(self.btn_wach, False, False, 0)

        self.lbl_modus = Gtk.Label()
        self.lbl_modus.set_tooltip_text(
            "Aktiver Modus der Chat-Werkzeuge. Mit „Anwenden“ gilt er auch für Goose.")
        hbox.pack_start(self.lbl_modus, False, False, 0)

        self.lbl_tempo = Gtk.Label(label="")
        self.lbl_tempo.get_style_context().add_class("eye-label")
        self.lbl_tempo.set_tooltip_text(
            "Tempo und Kontext der letzten Antwort (laut Ollama)")
        hbox.pack_start(self.lbl_tempo, False, False, 0)

        return hbox

    # ── Modus: Anzeige und Rueckfrage bei „Autonom“ ──
    def _update_modus_label(self):
        mid = self.cmb_mode.get_active_id() or "approve"
        ctx = self.lbl_modus.get_style_context()
        ctx.remove_class("modus-ok")
        ctx.remove_class("modus-auto")
        if mid == "auto":
            self.lbl_modus.set_text("⚠ AUTONOM")
            ctx.add_class("modus-auto")
        else:
            self.lbl_modus.set_text(MODUS_NAMEN.get(mid, mid))
            ctx.add_class("modus-ok")

    def _modus_setzen(self, mid):
        """Modus per Programm setzen, ohne Rueckfrage auszuloesen."""
        self._modus_guard = True
        try:
            self.cmb_mode.set_active_id(mid)
        finally:
            self._modus_guard = False
        self._modus_vorher = self.cmb_mode.get_active_id()
        self._update_modus_label()

    def _on_mode_changed(self, combo):
        neu = combo.get_active_id()
        if self._modus_guard or not neu or neu == self._modus_vorher:
            self._update_modus_label()
            return
        if neu == "auto":
            dlg = Gtk.MessageDialog(
                transient_for=self, modal=True,
                message_type=Gtk.MessageType.WARNING,
                buttons=Gtk.ButtonsType.NONE,
                text="Wirklich „Autonom“ einschalten?")
            dlg.format_secondary_text(
                "Im Modus „Autonom“ führen Maus- und Datei-Werkzeuge ihre Aktionen "
                "ohne Rückfrage aus. Nach „Anwenden“ startet „🤖 Agent“ Goose mit "
                "GOOSE_MODE=auto: Goose führt Befehle dann ohne Freigabe aus.")
            dlg.add_buttons("Abbrechen", Gtk.ResponseType.CANCEL,
                            "Autonom einschalten", Gtk.ResponseType.OK)
            dlg.set_default_response(Gtk.ResponseType.CANCEL)
            dlg.set_keep_above(True)
            antwort = dlg.run()
            dlg.destroy()
            if antwort != Gtk.ResponseType.OK:
                alt = self._modus_vorher or "approve"
                self._modus_setzen(alt)
                self._append_sys(f"Modus bleibt „{MODUS_NAMEN.get(alt, alt)}“.")
                return
            self._append_sys("⚠ Modus „Autonom“ gewählt: Werkzeuge fragen nicht mehr nach.")
        self._modus_vorher = neu
        self._update_modus_label()

    @staticmethod
    def _combo_text_setzen(combo, text):
        model = combo.get_model()
        for i, row in enumerate(model):
            if row[0] == text:
                combo.set_active(i)
                return True
        return False

    def _felder_aus_einstellungen(self, keys):
        """Felder an Werte angleichen, die anderswo geaendert wurden."""
        s = self.settings
        for key in keys:
            if key == "goose_mode":
                self._modus_setzen(s.get(key, "approve"))
            elif key == "temperature":
                self._combo_text_setzen(self.cmb_temp, str(s.get(key)))
            elif key == "num_ctx":
                self._combo_text_setzen(self.cmb_ctx, str(s.get(key)))
            elif key in self.switches:
                self.switches[key].set_active(bool(s.get(key)))
            elif key == "speech_output_enabled":
                self.speech_output.set_active(bool(s.get(key)))
            elif key == "base_model":
                self._combo_text_setzen(self.cmb_model, str(s.get(key)))

    # ── Gedanken-Seitenfenster ──
    def _on_gedanken_toggled(self, btn):
        on = btn.get_active()
        s = load_settings()
        s["gedanken_fenster"] = on
        save_settings(s)
        self.settings["gedanken_fenster"] = on
        if on:
            self.gedanken.platzieren()
            self.gedanken.show()
            self.gedanken.present()
        else:
            self.gedanken.hide()

    # ── Wach halten: Lebenszeichen + Standby-Sperre ──
    def _on_wach_toggled(self, btn):
        on = btn.get_active()
        s = load_settings()
        s["keepalive_enabled"] = on
        save_settings(s)
        self.settings["keepalive_enabled"] = on
        if on:
            self._keepalive_start()
        else:
            self._keepalive_stop()

    def _sleep_sperren(self):
        """Standby ueber logind sperren (wie systemd-inhibit). Die Sperre haengt
        an einem Dateideskriptor: endet Eye Chat, faellt sie automatisch weg."""
        if self._sleep_fd is not None:
            return True
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            res, fdl = bus.call_with_unix_fd_list_sync(
                "org.freedesktop.login1", "/org/freedesktop/login1",
                "org.freedesktop.login1.Manager", "Inhibit",
                GLib.Variant("(ssss)", ("sleep", "AnTiNeTz Eye Chat",
                                        "Verbindung zum KI-Server halten",
                                        "block")),
                GLib.VariantType("(h)"), Gio.DBusCallFlags.NONE, -1, None, None)
            self._sleep_fd = fdl.steal_fds()[res.unpack()[0]]
            return True
        except (GLib.Error, IndexError, TypeError):
            self._sleep_fd = None
            return False

    def _sleep_freigeben(self):
        if self._sleep_fd is not None:
            try:
                os.close(self._sleep_fd)
            except OSError:
                pass
            self._sleep_fd = None

    def _keepalive_start(self):
        try:
            iv = int(load_settings().get("keepalive_intervall", KEEPALIVE_DEFAULT))
        except (TypeError, ValueError):
            iv = KEEPALIVE_DEFAULT
        iv = max(30, min(iv, 1800))
        sperre = ("Standby gesperrt" if self._sleep_sperren()
                  else "Standby-Sperre nicht möglich")
        if self._ka_timer:
            GLib.source_remove(self._ka_timer)
        self._ka_timer = GLib.timeout_add_seconds(iv, self._keepalive_tick)
        self._ka_last_ok = None
        self._append_sys(f"⏰ Wach halten an: alle {iv} s ein Lebenszeichen an "
                         f"{self._host_label()}, Modell bleibt geladen; {sperre}.")
        self._keepalive_tick()

    def _keepalive_stop(self, quiet=False):
        if self._ka_timer:
            GLib.source_remove(self._ka_timer)
            self._ka_timer = None
        was_locked = self._sleep_fd is not None
        self._sleep_freigeben()
        if not quiet:
            self._append_sys("⏰ Wach halten aus"
                             + (" – Standby wieder erlaubt." if was_locked else "."))

    def _keepalive_tick(self):
        if not self.btn_wach.get_active():
            self._ka_timer = None
            return False
        if not self._ka_busy and not self.responding:
            self._ka_busy = True
            model = self.cmb_model.get_active_text()
            threading.Thread(target=self._keepalive_worker,
                             args=(self._get_active_host(), model),
                             daemon=True).start()
        return True

    def _keepalive_worker(self, host, model):
        """Lebenszeichen: /api/generate ohne Prompt laedt das Modell bzw. haelt
        es geladen (keep_alive) – erzeugt keinen Text, kostet kaum Rechenzeit."""
        err = ""
        try:
            if model and model != "ki-agent" and not model.startswith("ki-agent:"):
                data = json.dumps({"model": model, "keep_alive": "60m"}).encode()
                req = urllib.request.Request(
                    f"{host}/api/generate", data=data,
                    headers={"Content-Type": "application/json", **HTTP_HEADERS})
                with urllib.request.urlopen(req, timeout=120) as r:
                    r.read()
            elif not ollama_ok(host):
                err = "Host nicht erreichbar"
        except Exception as e:          # Netz/HTTP: nur melden, nie abstuerzen
            err = str(e)
        GLib.idle_add(self._keepalive_done, not err, err)

    def _keepalive_done(self, ok, err):
        self._ka_busy = False
        zeit = datetime.now().strftime("%H:%M:%S")
        self.btn_wach.set_tooltip_text(
            "Verbindung halten (Lebenszeichen + Standby-Sperre). Letztes "
            f"Lebenszeichen {zeit}: {'OK' if ok else 'fehlgeschlagen – ' + err}")
        if not ok and self._ka_last_ok is not False:
            self._append_sys(f"⏰ Lebenszeichen fehlgeschlagen ({zeit}): {err}")
        elif ok and self._ka_last_ok is False:
            self._append_sys(f"⏰ Lebenszeichen wieder OK ({zeit}).")
        self._ka_last_ok = ok
        return False

    # ── Dropdowns (Modell, Modus, Temperatur, Kontext) ──
    def _build_controls(self):
        grid = Gtk.Grid(column_spacing=10, row_spacing=2)
        grid.set_halign(Gtk.Align.CENTER)

        # Zeile 0: Modell + Modus
        lm = Gtk.Label(label="Modell")
        lm.get_style_context().add_class("eye-label")
        self.cmb_model = Gtk.ComboBoxText()
        self.cmb_model.get_style_context().add_class("eye-combo")
        initial_host = self.settings.get("ollama_host", OLLAMA_DEFAULT)
        cur = self.settings.get("base_model", "qwen2.5:3b")
        # Host offline: gespeichertes Modell trotzdem anzeigen
        initial_models = get_models(initial_host) or [cur]
        # gleiche Auswahl-Logik wie beim Host-Wechsel (kein ki-agent als Notnagel)
        self._start_model, self._start_model_found = self._fill_models(
            initial_models, cur)
        grid.attach(lm, 0, 0, 1, 1)
        grid.attach(self.cmb_model, 1, 0, 1, 1)

        lmo = Gtk.Label(label="Modus")
        lmo.get_style_context().add_class("eye-label")
        self.cmb_mode = Gtk.ComboBoxText()
        self.cmb_mode.get_style_context().add_class("eye-combo")
        modes = [("auto", "Autonom"), ("approve", "Freigabe"),
                 ("smart_approve", "Smart"), ("chat", "Nur Chat")]
        for mid, mname in modes:
            self.cmb_mode.append(mid, mname)
        self.cmb_mode.set_active_id(
            self.settings.get("goose_mode", "approve"))
        if not self.cmb_mode.get_active_id():
            self.cmb_mode.set_active_id("approve")
        self._modus_vorher = self.cmb_mode.get_active_id()
        self.cmb_mode.connect("changed", self._on_mode_changed)
        grid.attach(lmo, 2, 0, 1, 1)
        grid.attach(self.cmb_mode, 3, 0, 1, 1)

        # Zeile 1: Temperatur + Kontext
        lt = Gtk.Label(label="Temp")
        lt.get_style_context().add_class("eye-label")
        self.cmb_temp = Gtk.ComboBoxText()
        self.cmb_temp.get_style_context().add_class("eye-combo")
        temps = ["0.0", "0.1", "0.2", "0.3", "0.5", "0.7", "1.0"]
        for t in temps:
            self.cmb_temp.append_text(t)
        cur_t = str(self.settings.get("temperature", 0.2))
        if cur_t in temps:
            self.cmb_temp.set_active(temps.index(cur_t))
        else:
            self.cmb_temp.set_active(2)
        grid.attach(lt, 0, 1, 1, 1)
        grid.attach(self.cmb_temp, 1, 1, 1, 1)

        lc = Gtk.Label(label="Ctx")
        lc.get_style_context().add_class("eye-label")
        self.cmb_ctx = Gtk.ComboBoxText()
        self.cmb_ctx.get_style_context().add_class("eye-combo")
        ctxs = ["4096", "8192", "16384", "32768"]
        for c in ctxs:
            self.cmb_ctx.append_text(c)
        cur_c = str(self.settings.get("num_ctx", 16384))
        if cur_c in ctxs:
            self.cmb_ctx.set_active(ctxs.index(cur_c))
        else:
            self.cmb_ctx.set_active(2)
        grid.attach(lc, 2, 1, 1, 1)
        grid.attach(self.cmb_ctx, 3, 1, 1, 1)

        # Zeile 2: Ollama Host (Lokal / Colab-Tunnel / Cloudflare-Tunnel)
        lh = Gtk.Label(label="Host")
        lh.get_style_context().add_class("eye-label")
        cur_host = self.settings.get("ollama_host", OLLAMA_DEFAULT).rstrip("/")
        htype = self.settings.get("host_type") or infer_host_type(cur_host)
        if htype not in dict(HOST_TYPES):
            htype = infer_host_type(cur_host)
        colab_url = self.settings.get("colab_url") or (
            cur_host if htype == "colab" else "")
        cf_url = self.settings.get("cloudflare_url") or (
            cur_host if htype == "cloudflare" else "")

        # Je Host-Typ ein eigenes Feld; ein Stack zeigt nur das passende,
        # damit die Zeile nicht breiter wird (Platz im Auge ist knapp).
        self.host_stack = Gtk.Stack()
        self.host_stack.set_transition_type(Gtk.StackTransitionType.NONE)

        lbl_local = Gtk.Label(label=OLLAMA_DEFAULT.replace("http://", ""))
        lbl_local.get_style_context().add_class("eye-label-dim")
        lbl_local.set_halign(Gtk.Align.START)
        lbl_local.show()
        self.host_stack.add_named(lbl_local, "local")

        self.ent_colab = Gtk.Entry()
        self.ent_colab.set_placeholder_text("Colab-Tunnel-URL...")
        self.ent_colab.get_style_context().add_class("eye-entry")
        self.ent_colab.set_width_chars(30)
        self.ent_colab.set_text(colab_url)
        self.ent_colab.connect("activate", self._on_host_url_activate)
        self.ent_colab.show()
        self.host_stack.add_named(self.ent_colab, "colab")

        self.ent_cloudflare = Gtk.Entry()
        self.ent_cloudflare.set_placeholder_text("https://xyz.trycloudflare.com")
        self.ent_cloudflare.get_style_context().add_class("eye-entry")
        self.ent_cloudflare.set_width_chars(30)
        self.ent_cloudflare.set_text(cf_url)
        self.ent_cloudflare.set_tooltip_text(
            "URL eines Cloudflare-Tunnels zu einem Ollama-Server "
            "(z. B. cloudflared tunnel --url http://localhost:11434)")
        self.ent_cloudflare.connect("activate", self._on_host_url_activate)
        self.ent_cloudflare.show()
        self.host_stack.add_named(self.ent_cloudflare, "cloudflare")
        self.host_stack.set_visible_child_name(htype)

        self.cmb_host = Gtk.ComboBoxText()
        self.cmb_host.get_style_context().add_class("eye-combo")
        for hid, hname in HOST_TYPES:
            self.cmb_host.append(hid, hname)
        self.cmb_host.set_active_id(htype)
        self.cmb_host.connect("changed", self._on_host_changed)
        grid.attach(lh, 0, 2, 1, 1)
        grid.attach(self.cmb_host, 1, 2, 1, 1)
        grid.attach(self.host_stack, 2, 2, 2, 1)

        return grid

    # ── Toggle-Switches (Berechtigungen) ──
    def _build_toggles(self):
        hbox = Gtk.Box(spacing=10)
        hbox.set_halign(Gtk.Align.CENTER)

        self.switches = {}
        toggles = [
            ("terminal_erlaubt", "Terminal"),
            ("shell_rechte", "Shell"),
            ("internet_erlaubt", "Internet"),
            ("maussteuerung_enabled", "Maus"),
            ("dateien_erlaubt", "Dateien"),
            ("subagent_enabled", "SubAgent"),
        ]

        for key, label in toggles:
            box = Gtk.Box(spacing=3)
            lbl = Gtk.Label(label=label)
            lbl.get_style_context().add_class("eye-label")
            sw = Gtk.Switch()
            sw.get_style_context().add_class("eye-switch")
            sw.set_active(self.settings.get(key, False))
            sw.set_valign(Gtk.Align.CENTER)
            self.switches[key] = sw
            box.pack_start(lbl, False, False, 0)
            box.pack_start(sw, False, False, 0)
            hbox.pack_start(box, False, False, 0)

        return hbox

    # ── Chat-Bereich ──
    def _build_chat(self):
        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self.chat_buf = Gtk.TextBuffer()
        self.chat_view = Gtk.TextView(buffer=self.chat_buf)
        self.chat_view.set_editable(False)
        self.chat_view.set_cursor_visible(False)
        self.chat_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.chat_view.get_style_context().add_class("chat-view")

        self.tag_user = self.chat_buf.create_tag(
            "user", foreground="#e63946", weight=Pango.Weight.BOLD)
        self.tag_ai = self.chat_buf.create_tag(
            "ai", foreground="#4fc3f7", weight=Pango.Weight.BOLD)
        self.tag_sys = self.chat_buf.create_tag(
            "sys", foreground="#666666", style=Pango.Style.ITALIC)
        self.tag_text = self.chat_buf.create_tag(
            "text", foreground="#e0e0e0")
        self.tag_code = self.chat_buf.create_tag(
            "code", foreground="#a0d0a0", family="monospace")

        saved = self.settings.get("base_model", "?")
        active = getattr(self, "_start_model", None) or saved
        self._append_sys(f"AnTiNeTz Eye Chat {VERSION} bereit. Modell: " + active)
        if active != saved:
            self._append_sys(
                f"Gespeichertes Modell '{saved}' gibt es auf dem Host nicht – "
                f"'{active}' gewählt. Mit „Anwenden“ übernehmen.")

        sw.add(self.chat_view)
        return sw

    # ── Eingabezeile ──
    def _build_input(self):
        hbox = Gtk.Box(spacing=6)

        self.entry = Gtk.Entry()
        self.entry.set_placeholder_text("Nachricht eingeben...")
        self.entry.get_style_context().add_class("eye-entry")
        self.entry.connect("activate", self._on_send)
        hbox.pack_start(self.entry, True, True, 0)

        btn_send = Gtk.Button(label="Senden")
        btn_send.get_style_context().add_class("eye-btn")
        btn_send.connect("clicked", self._on_send)
        hbox.pack_start(btn_send, False, False, 0)

        btn_agent = Gtk.Button(label="🤖 Agent")
        btn_agent.get_style_context().add_class("eye-btn-flat")
        btn_agent.set_tooltip_text(
            "Aufgabe an den Agenten (Goose) übergeben: er führt Befehle aus, "
            "z. B. Ordner aufräumen. Läuft in einem eigenen Terminalfenster, "
            "dort gibst du jeden Befehl frei.")
        btn_agent.connect("clicked", self._on_agent)
        hbox.pack_start(btn_agent, False, False, 0)

        self.btn_voice = Gtk.Button(label="🎙")
        self.btn_voice.set_tooltip_text(
            "Sprache lokal aufnehmen und mit whisper.cpp transkribieren"
        )
        self.btn_voice.get_style_context().add_class("eye-btn-flat")
        self.btn_voice.connect("clicked", self._toggle_voice_input)
        hbox.pack_start(self.btn_voice, False, False, 0)

        self.speech_output = Gtk.CheckButton(label="Antwort vorlesen")
        self.speech_output.set_active(
            bool(self.settings.get("speech_output_enabled", False))
        )
        self.speech_output.set_tooltip_text(
            "Antworten lokal ueber Speech Dispatcher vorlesen"
        )
        self.speech_output.get_style_context().add_class("eye-label")
        hbox.pack_start(self.speech_output, False, False, 0)

        return hbox

    # ── Aufnahme-Steuerung ──
    def _build_recording(self):
        hbox = Gtk.Box(spacing=6)
        hbox.set_halign(Gtk.Align.CENTER)

        self.btn_rec = Gtk.Button(label="● REC")
        self.btn_rec.get_style_context().add_class("rec-btn")
        self.btn_rec.connect("clicked", self._on_rec)
        hbox.pack_start(self.btn_rec, False, False, 0)

        self.btn_pause = Gtk.Button(label="⏸")
        self.btn_pause.get_style_context().add_class("rec-pause")
        self.btn_pause.set_sensitive(False)
        self.btn_pause.connect("clicked", self._on_pause)
        hbox.pack_start(self.btn_pause, False, False, 0)

        self.btn_stop = Gtk.Button(label="⏹")
        self.btn_stop.get_style_context().add_class("rec-stop")
        self.btn_stop.set_sensitive(False)
        self.btn_stop.connect("clicked", self._on_stop)
        hbox.pack_start(self.btn_stop, False, False, 0)

        self.lbl_timer = Gtk.Label(label="00:00:00")
        self.lbl_timer.get_style_context().add_class("rec-timer")
        hbox.pack_start(self.lbl_timer, False, False, 0)

        self.btn_play = Gtk.Button(label="▶ Letzte")
        self.btn_play.get_style_context().add_class("eye-btn-flat")
        self.btn_play.connect("clicked", self._on_play_last)
        hbox.pack_start(self.btn_play, False, False, 0)

        return hbox

    # ── Footer (Speichern + Schliessen) ──
    def _build_footer(self):
        hbox = Gtk.Box(spacing=6)
        hbox.set_halign(Gtk.Align.CENTER)

        btn_clear = Gtk.Button(label="Chat leeren")
        btn_clear.get_style_context().add_class("eye-btn-flat")
        btn_clear.connect("clicked", self._on_clear)
        hbox.pack_start(btn_clear, False, False, 0)

        btn_print = Gtk.Button(label="🖨 Drucken")
        btn_print.get_style_context().add_class("eye-btn-flat")
        btn_print.set_tooltip_text(
            "Chatverlauf als HTML-Druckansicht im Browser oeffnen")
        btn_print.connect("clicked", self._on_print)
        hbox.pack_start(btn_print, False, False, 0)

        btn_settings = Gtk.Button(label="⚙ Einstellungen")
        btn_settings.get_style_context().add_class("eye-btn-flat")
        btn_settings.connect("clicked", self._open_settings)
        hbox.pack_start(btn_settings, False, False, 0)

        btn_apply = Gtk.Button(label="✔ Anwenden")
        btn_apply.get_style_context().add_class("eye-btn")
        btn_apply.connect("clicked", self._on_apply)
        hbox.pack_start(btn_apply, False, False, 0)

        btn_close = Gtk.Button(label="✕")
        btn_close.get_style_context().add_class("close-btn")
        btn_close.connect("clicked", lambda *_: self.destroy())
        hbox.pack_start(btn_close, False, False, 0)

        return hbox

    # ── Cairo: Auge zeichnen ──
    def _eye_path(self, cr, w, h):
        cx, cy = w / 2, h / 2
        tip = 45
        cr.move_to(tip, cy)
        cr.curve_to(w * 0.28, h * 0.06, w * 0.72, h * 0.06, w - tip, cy)
        cr.curve_to(w * 0.72, h * 0.94, w * 0.28, h * 0.94, tip, cy)
        cr.close_path()

    def _round_rect(self, cr, x, y, w, h, r):
        r = min(r, w / 2, h / 2)
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()

    def _extra_rects(self):
        """Griffleiste und Panel als (x, y, w, h, radius) aus der Allocation."""
        rects = []
        for wid, radius in ((getattr(self, "grip", None), 8),
                            (getattr(self, "panel", None), 12)):
            if wid is None or not wid.get_visible():
                continue
            a = wid.get_allocation()
            # Allocation ist relativ zum Overlay-Kindfenster -> ins Hauptfenster umrechnen
            pos = wid.translate_coordinates(self, 0, 0)
            if a.width > 1 and a.height > 1 and pos:
                x, y = pos[-2], pos[-1]
                rects.append((x, y, a.width, a.height, radius))
        return rects

    def _on_draw(self, widget, cr):
        # Auge immer in fester Groesse oben; darunter liegt das Panel
        w, h = W, H

        # Hintergrund transparent
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)

        # Griffleiste + Panel (Fuellung und roter Rand)
        for x, y, rw, rh, rad in self._extra_rects():
            self._round_rect(cr, x + 1, y + 1, rw - 2, rh - 2, rad)
            cr.set_source_rgba(0.04, 0.04, 0.04, 0.95)
            cr.fill_preserve()
            cr.set_source_rgba(0.90, 0.22, 0.27, 0.8)
            cr.set_line_width(2)
            cr.stroke()

        # Augen-Fuellung
        self._eye_path(cr, w, h)
        cr.set_source_rgba(0.04, 0.04, 0.04, 0.95)
        cr.fill()

        # Konzentrische Iris-Kreise
        cx, cy = w / 2, h / 2
        radii = [220, 170, 120, 70, 30]
        for i, r in enumerate(radii):
            cr.arc(cx, cy, r, 0, 2 * math.pi)
            alpha = 0.12 - i * 0.015
            if self.responding and i < 3:
                alpha += 0.06 * math.sin(self.pulse_phase + i * 0.8)
            cr.set_source_rgba(0.90, 0.22, 0.27, max(0.02, alpha))
            cr.set_line_width(1.5)
            cr.stroke()

        # Pupille (pulsierend wenn aktiv)
        if self.responding:
            pr = 25 + 8 * math.sin(self.pulse_phase * 2)
            cr.arc(cx, cy, pr, 0, 2 * math.pi)
            cr.set_source_rgba(0.90, 0.22, 0.27, 0.3 + 0.15 * math.sin(self.pulse_phase))
            cr.fill()

        # Augen-Rand (rot, leuchtend)
        self._eye_path(cr, w, h)
        cr.set_source_rgba(0.90, 0.22, 0.27, 0.8)
        cr.set_line_width(2.5)
        cr.stroke()

        # aeusserer Glow
        self._eye_path(cr, w, h)
        cr.set_source_rgba(0.90, 0.22, 0.27, 0.15)
        cr.set_line_width(6)
        cr.stroke()

        return False

    def _on_realize(self, widget):
        self._update_shape()

    def _position_right(self):
        screen = self.get_screen()
        monitor = screen.get_primary_monitor()
        if monitor < 0:
            window = self.get_window()
            monitor = screen.get_monitor_at_window(window) if window else 0
        geometry = screen.get_monitor_geometry(monitor)
        width, height = self.get_size()
        margin = 24
        x = max(geometry.x, geometry.x + geometry.width - width - margin)
        y = max(geometry.y, geometry.y + (geometry.height - height) // 2)
        self.move(x, y)
        return False

    def _update_shape(self):
        w, h = self.get_allocated_width(), self.get_allocated_height()
        if w < 10 or h < 10:
            return
        surface = cairo.ImageSurface(cairo.FORMAT_A1, w, h)
        cr = cairo.Context(surface)
        self._eye_path(cr, W, H)
        cr.fill()
        for x, y, rw, rh, rad in self._extra_rects():
            self._round_rect(cr, x, y, rw, rh, rad)
            cr.fill()
        region = Gdk.cairo_region_create_from_surface(surface)
        self.shape_combine_region(region)
        self.input_shape_combine_region(region)

    # ── Fenster ziehen ──
    def _on_header_press(self, widget, event):
        if event.button == 1:
            self.begin_move_drag(
                event.button, int(event.x_root), int(event.y_root), event.time
            )
            return True
        return False

    # ── Animation ──
    def _pulse_tick(self):
        if self.responding:
            self.pulse_phase += 0.08
            self.queue_draw()
        return True

    # ── Status ──
    def _refresh_status(self):
        # Netzabfragen im Hintergrund: ein langsamer Tunnel darf die GUI
        # nicht einfrieren. Dabei wird auch die Modellliste abgeglichen,
        # damit spaeter auf dem Server geladene Modelle erscheinen.
        if not self._status_busy:
            self._status_busy = True
            host = self._get_active_host()
            threading.Thread(target=self._status_worker, args=(host,),
                             daemon=True).start()

        gok = goose_running()
        self.lbl_goose.set_text("●" if gok else "○")
        ctx2 = self.lbl_goose.get_style_context()
        ctx2.remove_class("status-on")
        ctx2.remove_class("status-off")
        ctx2.add_class("status-on" if gok else "status-off")
        return True

    # ── Agent (Goose) ausfuehren ──
    @staticmethod
    def _goose_mode(s):
        """Goose-Modus aus den Einstellungen; Schalter koennen ihn nur
        einschraenken (Terminal aus -> chat, Shell aus -> approve)."""
        mode = s.get("goose_mode", "approve")
        if not s.get("terminal_erlaubt", True):
            return "chat"
        if not s.get("shell_rechte", True) and mode in ("auto", "smart_approve"):
            return "approve"
        return mode

    def _agent_system_text(self):
        """Feste Regeln zusaetzlich an Goose geben (Goose nutzt einen eigenen
        System-Prompt, das Modelfile-SYSTEM greift dort nicht sicher)."""
        parts = []
        for f in (REGELN, SYS / "ethik.txt", SCOPE):
            if f.exists():
                parts.append(f.read_text().strip())
        if WERKZEUGE.exists():
            parts.append(f"Werkzeugliste mit Grenzen (bei Bedarf lesen): {WERKZEUGE}")
        return "\n\n".join(parts)

    def _on_agent(self, *args):
        text = self.entry.get_text().strip()
        if not text:
            self._append_sys("Agent: bitte zuerst eine Aufgabe ins Eingabefeld schreiben.")
            return
        goose = shutil.which("goose") or str(Path.home() / ".local/bin/goose")
        term = shutil.which("x-terminal-emulator")
        if not Path(goose).is_file():
            self._append_sys("Agent: 'goose' nicht gefunden – Goose ist nicht installiert.")
            return
        if not term:
            self._append_sys("Agent: kein Terminalprogramm (x-terminal-emulator) gefunden.")
            return
        s = load_settings()
        mode = self._goose_mode(s)
        if mode == "chat":
            self._append_sys("Agent: Terminal ist in den Einstellungen gesperrt "
                             "(Modus 'Nur Chat') – Goose würde keine Befehle ausführen.")
        workdir = BASE / "workspace"
        if not workdir.is_dir():
            workdir = Path.home()
        # Startskript in eine private Temp-Datei: kein Quoting-Risiko mit dem Terminal
        fd, script = tempfile.mkstemp(prefix="ki-eye-agent-", suffix=".sh")
        with os.fdopen(fd, "w") as f:
            f.write("#!/bin/sh\n")
            f.write(f"cd {shlex.quote(str(workdir))}\n")
            f.write(f"export GOOSE_MODE={shlex.quote(mode)}\n")
            f.write(f"export OLLAMA_HOST={shlex.quote(self._get_active_host())}\n")
            f.write(f"rm -f {shlex.quote(script)}\n")
            f.write("echo " + shlex.quote(f"AnTiNeTz Agent – Modus: {mode}") + "\n")
            f.write(f"{shlex.quote(goose)} run -s -t {shlex.quote(text)} "
                    f"--system {shlex.quote(self._agent_system_text())}\n")
            f.write("echo; echo 'Agent beendet – Fenster mit Enter schließen.'; read _\n")
        os.chmod(script, 0o700)
        try:
            subprocess.Popen([term, "-e", script], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as e:
            self._append_sys(f"Agent konnte nicht gestartet werden: {e}")
            return
        self.entry.set_text("")
        self._append_user(text)
        self._append_sys(f"An den Agenten übergeben (Goose, Modus '{mode}'). "
                         "Befehle im Terminalfenster freigeben.")

    def _status_worker(self, host):
        ok = ollama_ok(host)
        models = get_models(host) if ok else []
        GLib.idle_add(self._apply_status, host, ok, models)

    def _apply_status(self, host, ok, models):
        self._status_busy = False
        if host != self._get_active_host():
            self._host_ok = None
            return False          # Host wurde inzwischen gewechselt
        self._set_ollama_status(ok)
        # Verbindungswaechter: Abbruch/Wiederkehr des Tunnels melden
        prev, self._host_ok = self._host_ok, ok
        if prev is True and not ok:
            self._lost_at = datetime.now().strftime("%H:%M")
            self._append_sys(
                f"⚠ Verbindung zu {self._host_label()} verloren ({self._lost_at}). "
                "Colab-Laufzeit beendet oder neue Tunnel-URL? Eye Chat prüft "
                "weiter alle 5 s.")
        elif prev is False and ok:
            self._append_sys(f"✔ {self._host_label()} wieder erreichbar "
                             f"(weg seit {getattr(self, '_lost_at', '?')}).")
        if ok and models:
            self._sync_model_list(models)
        return False

    def _sync_model_list(self, models):
        """Modell-Combo still an die Serverliste angleichen (Auswahl bleibt)."""
        model = self.cmb_model.get_model()
        current = [row[0] for row in model] if model is not None else []
        if current == models or self.cmb_model.props.popup_shown:
            return
        active = self.cmb_model.get_active_text()
        pick, _ = self._fill_models(
            models, [active, self.settings.get("base_model")])
        added = [m for m in models if m not in current]
        if added:
            self._append_sys("Neue Modelle auf dem Host: " + ", ".join(added))
        if active and pick != active:
            self._append_sys(
                f"Modell '{active}' ist auf dem Host nicht mehr vorhanden – "
                f"'{pick}' gewählt.")

    # ── Chat-Nachrichten ──
    def _append_sys(self, text):
        end = self.chat_buf.get_end_iter()
        self.chat_buf.insert_with_tags(end, f"[System] {text}\n", self.tag_sys)
        self._scroll_down()

    def _append_user(self, text):
        end = self.chat_buf.get_end_iter()
        self.chat_buf.insert_with_tags(end, "Du: ", self.tag_user)
        end = self.chat_buf.get_end_iter()
        self.chat_buf.insert_with_tags(end, text + "\n", self.tag_text)
        self._scroll_down()

    def _append_ai_start(self):
        end = self.chat_buf.get_end_iter()
        self.chat_buf.insert_with_tags(end, "KI: ", self.tag_ai)
        self._ai_mark = self.chat_buf.create_mark(None, self.chat_buf.get_end_iter(), True)

    def _append_ai_chunk(self, text):
        end = self.chat_buf.get_end_iter()
        self.chat_buf.insert_with_tags(end, text, self.tag_text)
        self._scroll_down()

    def _append_ai_end(self):
        end = self.chat_buf.get_end_iter()
        self.chat_buf.insert(end, "\n")
        self._scroll_down()

    def _scroll_down(self):
        # Eingerolltes Panel: neue Ausgabe/Fehler in der Leiste anzeigen
        if (hasattr(self, "btn_panel") and not self.panel_open
                and not self.panel_unread):
            self.panel_unread = True
            self._update_panel_label()
        parent = self.chat_view.get_parent()
        if parent is None:
            return
        adj = parent.get_vadjustment()
        GLib.idle_add(lambda: adj.set_value(adj.get_upper()))

    # ── Senden ──
    def _on_send(self, *args):
        text = self.entry.get_text().strip()
        if not text or self.responding or self.voice_busy or self.voice_proc:
            return
        self.entry.set_text("")
        self._append_user(text)

        model = self.cmb_model.get_active_text() or "qwen2.5:3b"
        self.chat_history.append({"role": "user", "content": text})

        self.responding = True
        self.queue_draw()
        self._append_ai_start()

        mode = self.cmb_mode.get_active_id() or "approve"
        tools = []
        if mode != "chat":
            if (self.switches["maussteuerung_enabled"].get_active()
                    and shutil.which("xdotool")):
                tools.append(MAUS_TOOL)
            if self.switches["dateien_erlaubt"].get_active():
                tools.append(DATEI_TOOL)
        # Denkmodus nur, wenn das Gedanken-Fenster offen ist (qwen3 denkt sonst
        # bei Werkzeugen sehr lange); ohne Fenster bleibt alles wie bisher.
        self._think_on = self.btn_gedanken.get_active()
        self._denk_hinweis = False
        self.gedanken.runde(text, model,
                            [t["function"]["name"] for t in tools],
                            self._think_on or not tools)
        threading.Thread(
            target=self._stream_response,
            args=(model, self._get_active_host(), tools, mode), daemon=True
        ).start()

    def _stream_response(self, model, host, tools=(), mode="approve"):
        try:
            caps = self._caps.get((host, model))
            if caps is None:
                caps = model_capabilities(host, model)
                if caps is not None:
                    self._caps[(host, model)] = caps
            self._model_caps = caps
            eigen = False
            if tools and caps is not None and "tools" not in caps:
                # Modell kann laut Ollama keine Werkzeuge: gleich den Ersatzweg nehmen
                eigen = True
                GLib.idle_add(self.gedanken.hinweis,
                              f"'{model}' unterstützt laut Ollama keine Werkzeuge – "
                              "Ersatzweg: Werkzeuge als Text beschrieben.")
            for _ in range(MAUS_MAX_SCHRITTE + 1):
                full, calls = self._chat_round(model, host, tools, eigen)
                if tools and not calls and not full.strip() and not eigen:
                    eigen = True
                    GLib.idle_add(self.gedanken.hinweis,
                                  "Leere Antwort – Ersatzweg: Werkzeuge als Text "
                                  "beschrieben, neuer Versuch.")
                    full, calls = self._chat_round(model, host, tools, eigen)
                    if not calls and not full.strip():
                        GLib.idle_add(self._append_sys,
                                      "Das Modell hat weder geantwortet noch ein Werkzeug "
                                      "benutzt. Werkzeugfähige Modelle: qwen3, qwen2.5.")
                if not calls:
                    break
                self.chat_history.append(
                    {"role": "assistant", "content": full, "tool_calls": calls})
                for call in calls:
                    fn = call.get("function", {})
                    name = fn.get("name") or "maus"
                    args = fn.get("arguments") or {}
                    if isinstance(args, str):
                        try:
                            args = json.loads(args)
                        except ValueError:
                            args = {}
                    GLib.idle_add(self.gedanken.werkzeug, name, args)
                    if name == "dateien" and DATEI_TOOL in tools:
                        result = self._run_datei_call(args, mode)
                    elif name == "maus" and MAUS_TOOL in tools:
                        result = self._run_maus_call(args, mode)
                    else:
                        result = f"Fehler: Werkzeug '{name}' ist nicht freigeschaltet."
                    GLib.idle_add(self.gedanken.ergebnis, result)
                    self.chat_history.append(
                        {"role": "tool", "tool_name": name, "content": result})
            else:
                GLib.idle_add(self._append_sys,
                              "Werkzeuge: Höchstzahl an Schritten erreicht, gestoppt.")
                full = ""
            self.chat_history.append({"role": "assistant", "content": full})
            GLib.idle_add(self.gedanken.hinweis, "✔ Antwort fertig.")
            GLib.idle_add(self._finish_response, full)
        except Exception as e:
            GLib.idle_add(self.gedanken.hinweis, f"Fehler: {e}")
            GLib.idle_add(self._append_ai_chunk, f"\n[Fehler: {e}]")
            GLib.idle_add(self._finish_response, "")

    def _chat_round(self, model, host, tools, eigen=False):
        """Eine Anfrage an /api/chat (Streaming). Gibt Text und Werkzeugaufrufe zurueck.

        eigen=True: Werkzeuge nicht ueber Ollamas "tools"-Feld, sondern als Text in
        der Anfrage beschreiben und <tool_call>-Bloecke selbst aus der Antwort lesen.
        Noetig, weil manche Ollama-Versionen gueltige Aufrufe von qwen3 verschlucken
        (leere Antwort)."""
        caps = self._model_caps
        kann_denken = None if caps is None else ("thinking" in caps)
        if self._think_on and kann_denken is not False:
            think = {"think": True}       # Gedanken-Fenster offen: Denkschritte holen
        elif tools and kann_denken is not False:
            think = {"think": False}      # qwen3 denkt bei Werkzeugen sonst sehr lange
        else:
            think = {}
        if self._think_on and kann_denken is False and not self._denk_hinweis:
            self._denk_hinweis = True
            GLib.idle_add(self.gedanken.hinweis,
                          f"'{model}' hat laut Ollama keinen Denkmodus – Antwort "
                          "ohne Denkschritte.")
        payload = json.dumps({
            "model": model,
            "messages": (self._tool_messages(tools, eigen) if tools
                         else self.chat_history[-20:]),
            "stream": True,
            # Modell 30 min im (GPU-)Speicher halten statt 5 min Standard
            "keep_alive": "30m",
            "options": {
                "temperature": float(
                    self.cmb_temp.get_active_text() or "0.2"),
                "num_ctx": int(
                    self.cmb_ctx.get_active_text() or "16384"),
            },
            **think,
            **({"tools": list(tools)} if tools and not eigen else {}),
        }).encode()

        req = urllib.request.Request(
            f"{host}/api/chat",
            data=payload,
            headers={"Content-Type": "application/json", **HTTP_HEADERS},
        )
        full_response = []
        calls = []

        try:
            resp = urllib.request.urlopen(req, timeout=180)
        except urllib.error.HTTPError as e:
            # Modelle ohne Denkmodus lehnen "think" ab -> ohne erneut versuchen
            if not think or e.code != 400:
                raise
            data = json.loads(payload)
            data.pop("think", None)
            if self._think_on:
                GLib.idle_add(self.gedanken.hinweis,
                              f"'{model}' hat keinen Denkmodus – Antwort ohne "
                              "Denkschritte.")
            req = urllib.request.Request(
                f"{host}/api/chat", data=json.dumps(data).encode(),
                headers={"Content-Type": "application/json", **HTTP_HEADERS})
            resp = urllib.request.urlopen(req, timeout=180)
        state = {"in": False}
        with resp:
            for line in resp:
                if not line.strip():
                    continue
                try:
                    chunk = json.loads(line)
                except json.JSONDecodeError:
                    continue
                msg = chunk.get("message", {})
                thinking = msg.get("thinking") or ""
                # aeltere Vorlagen liefern das Denken als <think>…</think> im Text
                gedacht, content = self._split_think(msg.get("content", ""), state)
                thinking += gedacht
                if thinking:
                    GLib.idle_add(self.gedanken.denken, thinking)
                if content:
                    full_response.append(content)
                    if not eigen:      # eigene Aufrufe erst nach dem Auslesen zeigen
                        GLib.idle_add(self._append_ai_chunk, content)
                calls.extend(msg.get("tool_calls") or [])
                if chunk.get("done"):
                    num_ctx = int(self.cmb_ctx.get_active_text() or "16384")
                    GLib.idle_add(self._zeige_werte, model,
                                  antwort_werte(chunk, num_ctx), num_ctx)
                    break
        GLib.idle_add(self.gedanken.runde_ende)

        full = "".join(full_response)
        if eigen:
            full, calls = self._lies_tool_calls(full)
            if full.strip():
                GLib.idle_add(self._append_ai_chunk, full)
        return full, calls

    def _zeige_werte(self, model, werte, num_ctx):
        self._letzte_werte = werte
        teile = []
        if werte["tps"]:
            teile.append(f"{werte['tps']:.0f} Tok/s")
        if werte["anteil"] is not None:
            teile.append(f"Ktx ~{min(werte['anteil'], 9.99) * 100:.0f} %")
        self.lbl_tempo.set_text(" · ".join(teile))
        caps = self._model_caps
        faehig = ", ".join(sorted(caps)) if caps else "unbekannt"
        self.lbl_tempo.set_tooltip_text(
            f"{model}: {werte['tokens']} Token Antwort, {werte['prompt']} Token "
            f"Eingabe, Kontext {num_ctx}.\nFähigkeiten laut Ollama: {faehig}")
        if (werte["anteil"] or 0) >= 0.8 and not self._ktx_gewarnt:
            self._ktx_gewarnt = True
            self._append_sys(
                f"⚠ Kontext zu ca. {werte['anteil'] * 100:.0f} % voll – ältere "
                "Nachrichten fallen bald heraus. „Leeren“ oder Ctx erhöhen.")
        return False

    @staticmethod
    def _split_think(text, state):
        """Streaming-Text in (Denken, Antwort) teilen; state merkt sich, ob
        gerade ein <think>-Block offen ist (ueber Chunk-Grenzen hinweg)."""
        denken, antwort = [], []
        while text:
            if state["in"]:
                i = text.find("</think>")
                if i < 0:
                    denken.append(text)
                    break
                denken.append(text[:i])
                text = text[i + len("</think>"):]
                state["in"] = False
            else:
                i = text.find("<think>")
                if i < 0:
                    antwort.append(text)
                    break
                antwort.append(text[:i])
                text = text[i + len("<think>"):]
                state["in"] = True
        return "".join(denken), "".join(antwort)

    @staticmethod
    def _lies_tool_calls(text):
        """<tool_call>{"name": ..., "arguments": {...}}</tool_call> aus dem Text holen."""
        calls = []
        for m in re.finditer(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", text, re.S):
            try:
                obj = json.loads(m.group(1))
            except ValueError:
                continue
            if isinstance(obj, dict) and obj.get("name"):
                calls.append({"function": {"name": obj["name"],
                                           "arguments": obj.get("arguments") or {}}})
        rest = re.sub(r"<tool_call>.*?</tool_call>", "", text, flags=re.S)
        rest = re.sub(r"<think>.*?</think>", "", rest, flags=re.S)
        return rest.strip(), calls

    # ── Maussteuerung ausfuehren ──
    @staticmethod
    def _screens():
        try:
            out = subprocess.run(["xrandr", "--query"], capture_output=True,
                                 text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return ""
        mon = re.findall(r"^(\S+) connected (primary )?(\d+)x(\d+)\+(\d+)\+(\d+)",
                         out, re.M)
        parts = []
        for name, prim, w, h, x, y in mon:
            w, h, x, y = map(int, (w, h, x, y))
            parts.append(f"{name}{' (Hauptbildschirm)' if prim else ''} {w}x{h} "
                         f"bei x={x} y={y}, Mitte x={x + w // 2} y={y + h // 2}")
        return "; ".join(parts)

    def _tool_messages(self, tools, eigen=False):
        """Verlauf fuer eine Anfrage mit Werkzeugen: die letzte Nutzernachricht
        bekommt Bildschirmmasse bzw. die Benutzerordner angehaengt (nur fuer diese
        Anfrage), damit das Modell nichts raet."""
        msgs = [dict(m) for m in self.chat_history[-30:]]
        if eigen:
            for m in msgs:
                if m.get("tool_calls"):
                    m["content"] = (m.get("content") or "") + "".join(
                        "<tool_call>" + json.dumps(
                            {"name": c.get("function", {}).get("name"),
                             "arguments": c.get("function", {}).get("arguments")},
                            ensure_ascii=False) + "</tool_call>"
                        for c in m.pop("tool_calls"))
                elif m.get("role") == "tool":
                    m["role"] = "user"
                    m["content"] = f"<tool_response>\n{m.get('content')}\n</tool_response>"
                    m.pop("tool_name", None)
        extra = []
        if MAUS_TOOL in tools:
            screens = self._screens()
            if screens:
                extra.append(f"[Bildschirme: {screens}]")
        if DATEI_TOOL in tools:
            home = Path.home()
            dirs = ", ".join(
                f"{k}=~/{v.relative_to(home)}" for k, v in xdg_ordner().items()
                if v.is_dir() and home in v.parents)
            extra.append(f"[Home-Ordner: {home}. Benutzerordner: {dirs}]")
        if eigen:
            extra.append(
                "[Werkzeuge: Du kannst diese Funktionen aufrufen:\n"
                + "\n".join(json.dumps(t["function"], ensure_ascii=False) for t in tools)
                + "\nFuer einen Aufruf antworte NUR mit\n<tool_call>\n"
                '{"name": <funktionsname>, "arguments": <argumente-als-json>}'
                "\n</tool_call>\nNach dem Ergebnis (<tool_response>) machst du weiter "
                "oder antwortest normal.]")
        for m in reversed(msgs):
            if m.get("role") == "user" and not str(m.get("content", "")).startswith(
                    "<tool_response>"):
                if extra:
                    m["content"] = m["content"] + "\n\n" + "\n".join(extra)
                break
        return msgs

    def _ask_maus(self, beschreibung, titel="Maussteuerung freigeben?"):
        """Freigabe-Dialog im GUI-Thread; blockiert den Arbeits-Thread bis zur Antwort."""
        done = threading.Event()
        answer = {"ok": False}

        def show():
            dlg = Gtk.MessageDialog(
                transient_for=self, modal=True,
                message_type=Gtk.MessageType.QUESTION,
                buttons=Gtk.ButtonsType.YES_NO,
                text=titel)
            dlg.format_secondary_text(beschreibung)
            dlg.set_keep_above(True)
            answer["ok"] = dlg.run() == Gtk.ResponseType.YES
            dlg.destroy()
            done.set()
            return False

        GLib.idle_add(show)
        done.wait()
        return answer["ok"]

    # ── Datei-Werkzeug ausfuehren ──
    @staticmethod
    def _freier_name(ziel):
        """Nie ueberschreiben: bei Namensgleichheit 'name (2).ext' usw."""
        if not ziel.exists():
            return ziel
        for i in range(2, 1000):
            kand = ziel.with_name(f"{ziel.stem} ({i}){ziel.suffix}")
            if not kand.exists():
                return kand
        raise ValueError(f"kein freier Name fuer {ziel}")

    def _plane_verschiebungen(self, liste):
        """Pruefen und Zielpfade festlegen, noch nichts verschieben."""
        if not isinstance(liste, list) or not liste:
            raise ValueError("verschiebungen fehlt")
        if len(liste) > DATEI_MAX_VERSCHIEBUNGEN:
            raise ValueError(f"hoechstens {DATEI_MAX_VERSCHIEBUNGEN} Dateien pro Aufruf")
        geschuetzt = {Path.home().resolve(), *[v.resolve() for v in xdg_ordner().values()]}
        plan, fehler, belegt = [], [], set()
        for v in liste:
            try:
                q = home_pfad((v or {}).get("quelle"))
                z = home_pfad((v or {}).get("ziel"))
                if not q.exists() and not q.is_symlink():
                    raise ValueError(f"{q} gibt es nicht")
                if q.resolve() in geschuetzt:
                    raise ValueError(f"{q} ist ein Benutzerordner und bleibt, wo er ist")
                if z.is_dir():
                    z = z / q.name
                if q.is_dir() and (z == q or q in z.parents):
                    raise ValueError(f"{q} kann nicht in sich selbst verschoben werden")
                if z == q:
                    raise ValueError(f"{q}: Quelle und Ziel sind gleich")
                z = self._freier_name(z)
                while z in belegt:
                    z = z.with_name(f"{z.stem}_{len(belegt)}{z.suffix}")
                belegt.add(z)
                plan.append((q, z))
            except (ValueError, TypeError, AttributeError) as e:
                fehler.append(str(e))
        return plan, fehler

    def _run_datei_call(self, args, mode):
        aktion = str(args.get("aktion") or "").lower()
        if not aktion and args.get("verschiebungen"):
            aktion = "verschiebe"
        home = Path.home()
        kurz = lambda p: "~/" + str(p.relative_to(home)) if home in p.parents else str(p)
        try:
            if aktion == "liste":
                d = home_pfad(args.get("pfad") or "~")
                if not d.is_dir():
                    return f"Fehler: {d} ist kein Ordner"
                eintraege = sorted(d.iterdir(), key=lambda e: e.name.lower())
                eintraege = [e for e in eintraege if not e.name.startswith(".")]
                zeilen = []
                for e in eintraege[:DATEI_MAX_LISTE]:
                    if e.is_dir():
                        zeilen.append(f"[Ordner] {e.name}")
                    else:
                        try:
                            groesse = e.stat().st_size
                        except OSError:
                            groesse = 0
                        typ = e.suffix.lower().lstrip(".") or "ohne Endung"
                        zeilen.append(f"{e.name} | {typ} | {groesse // 1024} KB")
                rest = len(eintraege) - DATEI_MAX_LISTE
                if rest > 0:
                    zeilen.append(f"… und {rest} weitere")
                GLib.idle_add(self._append_sys,
                              f"📁 liste {kurz(d)} ({len(eintraege)} Einträge)")
                return f"Inhalt von {d} ({len(eintraege)} Einträge):\n" + (
                    "\n".join(zeilen) or "(leer)")

            if aktion == "ordner":
                d = home_pfad(args.get("pfad"))
                if d.exists():
                    return f"{d} gibt es schon"
                if mode != "auto" and not self._ask_maus(
                        f"Ordner anlegen: {kurz(d)}", "Datei-Werkzeug freigeben?"):
                    GLib.idle_add(self._append_sys, f"📁 Nicht freigegeben: Ordner {kurz(d)}")
                    return "Vom Nutzer abgelehnt."
                d.mkdir(parents=True)
                GLib.idle_add(self._append_sys, f"📁 Ordner angelegt: {kurz(d)}")
                return f"Ordner {d} angelegt"

            if aktion == "verschiebe":
                plan, fehler = self._plane_verschiebungen(args.get("verschiebungen"))
                if not plan:
                    return "Nichts verschoben. Fehler: " + "; ".join(fehler or ["leer"])
                zeilen = [f"{kurz(q)}  →  {kurz(z)}" for q, z in plan]
                text = "\n".join(zeilen[:15])
                if len(zeilen) > 15:
                    text += f"\n… und {len(zeilen) - 15} weitere"
                if fehler:
                    text += f"\n\nÜbersprungen ({len(fehler)}): " + "; ".join(fehler[:5])
                if mode != "auto" and not self._ask_maus(
                        text, f"{len(plan)} Datei(en) verschieben?"):
                    GLib.idle_add(self._append_sys,
                                  f"📁 Nicht freigegeben: {len(plan)} Verschiebungen")
                    return "Vom Nutzer abgelehnt. Frage nach, was anders sein soll."
                ok, fehlgeschlagen = [], []
                for q, z in plan:
                    try:
                        z.parent.mkdir(parents=True, exist_ok=True)
                        if z.exists():            # inzwischen belegt
                            z = self._freier_name(z)
                        shutil.move(str(q), str(z))
                        ok.append(f"{kurz(q)} -> {kurz(z)}")
                    except (OSError, shutil.Error, ValueError) as e:
                        fehlgeschlagen.append(f"{kurz(q)}: {e}")
                GLib.idle_add(self._append_sys,
                              f"📁 {len(ok)} verschoben"
                              + (f", {len(fehlgeschlagen)} fehlgeschlagen" if fehlgeschlagen else "")
                              + (f", {len(fehler)} übersprungen" if fehler else ""))
                antwort = f"{len(ok)} verschoben:\n" + "\n".join(ok[:100])
                if fehlgeschlagen or fehler:
                    antwort += "\nNicht verschoben:\n" + "\n".join(fehlgeschlagen + fehler)
                return antwort

            return "Fehler: unbekannte Aktion. Erlaubt: liste, ordner, verschiebe"
        except (ValueError, OSError) as e:
            GLib.idle_add(self._append_sys, f"📁 Abgelehnt: {e}")
            return f"Fehler: {e}"

    @staticmethod
    def _maus_cmd(a):
        """Werkzeug-Argumente in einen xdotool-Aufruf uebersetzen (ohne Shell)."""
        aktion = str(a.get("aktion") or "").lower()
        if not aktion and a.get("x") is not None and a.get("y") is not None:
            aktion = a["aktion"] = "move"     # manche Modelle lassen "aktion" weg
        if aktion not in MAUS_AKTIONEN:
            raise ValueError(f"unbekannte Aktion '{aktion}'")

        def xy(required):
            if a.get("x") is None or a.get("y") is None:
                if required:
                    raise ValueError("x und y fehlen")
                return None
            return str(int(a["x"])), str(int(a["y"]))

        if aktion == "move":
            return [["mousemove", "--sync", *xy(True)]]
        if aktion in ("click", "rightclick", "doubleclick"):
            pos = xy(False)
            pre = [["mousemove", "--sync", *pos]] if pos else []
            if aktion == "doubleclick":
                return pre + [["click", "--repeat", "2", "--delay", "80", "1"]]
            return pre + [["click", "3" if aktion == "rightclick" else "1"]]
        if aktion == "type":
            text = str(a.get("text", ""))
            if not text:
                raise ValueError("text fehlt")
            return [["type", "--clearmodifiers", "--delay", "30", text[:500]]]
        if aktion == "key":
            keys = str(a.get("text", "")).strip()
            if not keys:
                raise ValueError("text (Taste) fehlt")
            return [["key", "--clearmodifiers", *keys.split()]]
        if aktion == "scroll":
            btn = "4" if str(a.get("richtung", "down")) == "up" else "5"
            n = max(1, min(int(a.get("schritte") or 3), 20))
            return [["click", "--repeat", str(n), "--delay", "50", btn]]
        if aktion == "getpos":
            return [["getmouselocation"]]
        if aktion == "windowfocus":
            titel = str(a.get("titel", "")).strip()
            if not titel:
                raise ValueError("titel fehlt")
            return [["search", "--onlyvisible", "--name", titel,
                     "windowactivate", "--sync", "%1"]]
        return []   # getscreen, windowlist, wait: eigene Behandlung

    def _run_maus_call(self, args, mode):
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                args = {}
        try:
            cmds = self._maus_cmd(args)
            aktion = str(args.get("aktion")).lower()
            beschreibung = ", ".join(f"{k}={v}" for k, v in args.items())
        except (ValueError, TypeError) as e:
            beschreibung = ", ".join(f"{k}={v}" for k, v in args.items())
            GLib.idle_add(self._append_sys, f"🖱 Abgelehnt ({beschreibung}): {e}")
            return f"Fehler: {e}"
        lesend = aktion in ("getpos", "getscreen", "windowlist", "wait")
        if mode != "auto" and not lesend and not self._ask_maus(beschreibung):
            GLib.idle_add(self._append_sys, f"🖱 Nicht freigegeben: {beschreibung}")
            return "Vom Nutzer abgelehnt. Frage nach, was stattdessen passieren soll."
        GLib.idle_add(self._append_sys, f"🖱 {beschreibung}")
        try:
            if aktion == "wait":
                time.sleep(max(0.0, min(float(args.get("sekunden") or 1), 10.0)))
                return "gewartet"
            if aktion == "getscreen":
                out = subprocess.run(["xrandr", "--query"], capture_output=True,
                                     text=True, timeout=10).stdout
                mon = re.findall(r"^(\S+) connected (?:primary )?(\d+x\d+\+\d+\+\d+)",
                                 out, re.M)
                return "; ".join(f"{n}: {g}" for n, g in mon) or "keine Monitore gefunden"
            if aktion == "windowlist":
                r = subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "."],
                                   capture_output=True, text=True, timeout=10)
                lines = []
                for wid in r.stdout.split()[:40]:
                    name = subprocess.run(["xdotool", "getwindowname", wid],
                                          capture_output=True, text=True,
                                          timeout=5).stdout.strip()
                    geo = subprocess.run(["xdotool", "getwindowgeometry", wid],
                                         capture_output=True, text=True,
                                         timeout=5).stdout.split("\n")[1:3]
                    if name:
                        lines.append(f"{name} | {' '.join(g.strip() for g in geo)}")
                return "\n".join(lines) or "keine Fenster"
            outs = []
            for c in cmds:
                r = subprocess.run(["xdotool", *c], capture_output=True,
                                   text=True, timeout=30)
                if r.returncode != 0:
                    return f"Fehler: {r.stderr.strip() or 'xdotool fehlgeschlagen'}"
                outs.append(r.stdout.strip())
                time.sleep(0.1)
            time.sleep(0.3)   # sichtbar fuer den Nutzer
            return " ".join(o for o in outs if o) or "ok"
        except (OSError, subprocess.SubprocessError, ValueError) as e:
            return f"Fehler: {e}"

    def _finish_response(self, response=""):
        self._append_ai_end()
        self.responding = False
        self.queue_draw()
        if response and self.speech_output.get_active():
            threading.Thread(
                target=self._speak_response, args=(response,), daemon=True
            ).start()

    def _toggle_voice_input(self, *args):
        if self.voice_busy:
            return
        if self.voice_proc:
            self.voice_busy = True
            self.btn_voice.set_sensitive(False)
            self.btn_voice.set_label("…")
            proc, audio_path = self.voice_proc, self.voice_file
            self.voice_proc = None
            self.voice_file = None
            threading.Thread(
                target=self._transcribe_recording,
                args=(proc, audio_path),
                daemon=True,
            ).start()
            return

        recorder = shutil.which("pw-record")
        if not recorder:
            self._append_sys("Spracheingabe benoetigt PipeWire (pw-record).")
            return
        try:
            fd, audio_path = tempfile.mkstemp(
                prefix="ki-eye-voice-", suffix=".wav"
            )
            os.close(fd)
        except OSError as e:
            self._append_sys(f"Temporäre Audiodatei konnte nicht angelegt werden: {e}")
            return
        try:
            proc = subprocess.Popen(
                [recorder, "--target", "auto", "--format", "s16",
                 "--rate", "16000", "--channels", "1", audio_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as e:
            os.unlink(audio_path)
            self._append_sys(f"Mikrofonaufnahme konnte nicht starten: {e}")
            return
        self.voice_proc = proc
        self.voice_file = audio_path
        self.btn_voice.set_label("■ Stop")
        self._append_sys("Mikrofon aktiv. Zum Beenden erneut 🎙 druecken.")
        GLib.timeout_add(500, self._check_voice_recorder)

    def _check_voice_recorder(self):
        if not self.voice_proc:
            return False
        code = self.voice_proc.poll()
        if code is None:
            return True
        audio_path = self.voice_file
        self.voice_proc = None
        self.voice_file = None
        self.btn_voice.set_label("🎙")
        if audio_path and os.path.exists(audio_path):
            os.unlink(audio_path)
        self._append_sys(
            f"Mikrofonaufnahme wurde unerwartet beendet (Status {code})."
        )
        return False

    def _transcribe_recording(self, proc, audio_path):
        try:
            proc.send_signal(signal.SIGINT)
            proc.wait(timeout=8)
            if not audio_path or not os.path.isfile(audio_path) or os.path.getsize(audio_path) <= 44:
                raise RuntimeError("Keine Audiodaten aufgenommen. Mikrofon pruefen.")
            text = transcribe_audio(audio_path)
            GLib.idle_add(self._insert_transcription, text)
        except subprocess.TimeoutExpired:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                proc.kill()
                proc.wait()
            GLib.idle_add(
                self._voice_error,
                "Mikrofonaufnahme liess sich nicht sauber beenden.",
            )
        except Exception as e:
            GLib.idle_add(self._voice_error, str(e))
        finally:
            if audio_path and os.path.exists(audio_path):
                os.unlink(audio_path)
            GLib.idle_add(self._finish_voice_input)

    def _insert_transcription(self, text):
        current = self.entry.get_text().strip()
        self.entry.set_text(f"{current} {text}".strip())
        self.entry.grab_focus()
        self._append_sys("Sprache erkannt. Bitte pruefen und mit Enter senden.")
        return False

    def _voice_error(self, message):
        self._append_sys(f"Spracheingabe: {message}")
        return False

    def _finish_voice_input(self):
        self.voice_busy = False
        self.btn_voice.set_sensitive(True)
        self.btn_voice.set_label("🎙")
        return False

    def _speak_response(self, text):
        speaker = shutil.which("spd-say")
        if not speaker:
            GLib.idle_add(
                self._voice_error,
                "Antwortausgabe benoetigt den Befehl spd-say (Speech Dispatcher).",
            )
            return
        try:
            subprocess.run(
                [speaker, "--", text], check=True, timeout=180,
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
            )
        except subprocess.CalledProcessError as e:
            detail = (e.stderr or "").strip()
            GLib.idle_add(
                self._voice_error,
                f"Vorlesen fehlgeschlagen: {detail or e}",
            )
        except subprocess.TimeoutExpired:
            GLib.idle_add(self._voice_error, "Vorlesen ueberschritt das Zeitlimit.")
        except OSError as e:
            GLib.idle_add(self._voice_error, f"Vorlesen fehlgeschlagen: {e}")

    def _cleanup_voice(self, *args):
        proc = self.voice_proc
        self.voice_proc = None
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except ProcessLookupError:
                pass
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        if self.voice_file and os.path.exists(self.voice_file):
            os.unlink(self.voice_file)
        self.voice_file = None

    def _on_clear(self, *args):
        self.chat_buf.set_text("")
        self.chat_history.clear()
        self._ktx_gewarnt = False
        self._append_sys("Chat geleert.")

    def _open_settings(self, *args):
        try:
            tool = SYS / "ki-einstellungen.py"
            if not tool.is_file():
                self._append_sys(f"Einstellungsprogramm fehlt: {tool.name} "
                                 "(optional, nicht Teil von Eye Chat).")
                return
            subprocess.Popen([sys.executable or "python3", str(tool)])
        except Exception as e:
            self._append_sys(f"Einstellungen konnten nicht gestartet werden: {e}")

    def _host_entry(self, htype=None):
        """Eingabefeld zum Host-Typ (None fuer lokal)."""
        htype = htype or self.cmb_host.get_active_id()
        return {"colab": self.ent_colab,
                "cloudflare": self.ent_cloudflare}.get(htype)

    def _host_label(self, htype=None):
        return dict(HOST_TYPES).get(htype or self.cmb_host.get_active_id(),
                                    "Lokal")

    def _on_host_changed(self, combo):
        htype = combo.get_active_id() or "local"
        self.host_stack.set_visible_child_name(htype)
        entry = self._host_entry(htype)
        if entry is not None:
            entry.grab_focus()
            if entry.get_text().strip():
                host = self._get_active_host()
                GLib.timeout_add(150, lambda: self._refresh_models_for_host(host))
        else:
            GLib.timeout_add(150, lambda: self._refresh_models_for_host(OLLAMA_DEFAULT))

    def _on_host_url_activate(self, entry):
        """Enter im URL-Feld: Modelle des Tunnels sofort pruefen."""
        if entry is self._host_entry():
            self._refresh_models_for_host(self._get_active_host())

    def _fill_models(self, models, prefer=None):
        """Modell-Combo neu fuellen; bevorzugtes Modell aktivieren, sonst
        das erste brauchbare (nicht das abgeleitete Agenten-Modell).
        Gibt (aktives Modell, prefer_gefunden) zurueck."""
        self.cmb_model.remove_all()
        for m in models:
            self.cmb_model.append_text(m)
        if not models:
            return None, False
        prefs = prefer if isinstance(prefer, (list, tuple)) else [prefer]
        for p in prefs:
            if p and p in models:
                self.cmb_model.set_active(models.index(p))
                return p, p == prefs[0]
        base = [m for m in models if m.split(":")[0] != AGENT_MODEL]
        pick = (base or models)[0]
        self.cmb_model.set_active(models.index(pick))
        return pick, False

    def _set_ollama_status(self, ok):
        self.lbl_ollama.set_text("●" if ok else "○")
        ctx = self.lbl_ollama.get_style_context()
        ctx.remove_class("status-on")
        ctx.remove_class("status-off")
        ctx.add_class("status-on" if ok else "status-off")

    def _refresh_models_for_host(self, host):
        ok = ollama_ok(host)
        self._set_ollama_status(ok)
        if not ok:
            self._append_sys(f"Keine Verbindung zu {host} – Modellliste unverändert.")
            return False
        # erst das gerade gewaehlte, dann das gespeicherte Modell bevorzugen
        prefer = [self.cmb_model.get_active_text(), self.settings.get("base_model")]
        models = get_models(host)
        self._fill_models(models, prefer)
        self._append_sys(f"Host geprüft: {len(models)} Modell(e) verfügbar.")
        return False

    def _refresh_models(self, prefer=None):
        """Modellliste vom aktuellen Host neu laden.
        Gibt (host, models, ok, aktives_modell, prefer_gefunden) zurueck."""
        host = self._get_active_host()
        ok = ollama_ok(host)
        self._set_ollama_status(ok)
        if not ok:
            return host, [], False, None, False
        models = get_models(host)
        active, found = self._fill_models(models, prefer)
        return host, models, True, active, found

    def _get_active_host(self):
        entry = self._host_entry()
        if entry is not None:
            url = normalize_url(entry.get_text())
            if url:
                return url
        return OLLAMA_DEFAULT

    # ── Aufnahme ──
    def _on_rec(self, *args):
        if self.recorder_pid:
            return
        REC_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        self.rec_file = REC_DIR / f"sitzung-{ts}.ogv"

        cmd = [
            "recordmydesktop", "--no-sound", "--fps", "10",
            "-o", str(self.rec_file),
        ]
        try:
            proc = subprocess.Popen(cmd)
            self.recorder_pid = proc.pid
            self.rec_start = time.time()
            self.rec_offset = 0.0
            self.rec_paused = False
            self.btn_rec.set_sensitive(False)
            self.btn_pause.set_sensitive(True)
            self.btn_stop.set_sensitive(True)
            self.timer_id = GLib.timeout_add(500, self._update_timer)
            self._append_sys(f"Aufnahme gestartet: {self.rec_file.name}")
        except Exception as e:
            self._append_sys(f"Aufnahme-Fehler: {e}")

    def _on_pause(self, *args):
        if not self.recorder_pid:
            return
        try:
            os.kill(self.recorder_pid, signal.SIGUSR1)
        except ProcessLookupError:
            return
        if self.rec_paused:
            self.rec_start = time.time()
            self.rec_paused = False
            self.btn_pause.set_label("⏸")
            self._append_sys("Aufnahme fortgesetzt.")
        else:
            self.rec_offset += time.time() - self.rec_start
            self.rec_paused = True
            self.btn_pause.set_label("▶")
            self._append_sys("Aufnahme pausiert.")

    def _on_stop(self, *args):
        if not self.recorder_pid:
            return
        try:
            os.kill(self.recorder_pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        self.recorder_pid = None
        self.btn_rec.set_sensitive(True)
        self.btn_pause.set_sensitive(False)
        self.btn_stop.set_sensitive(False)
        self.btn_pause.set_label("⏸")
        if self.timer_id:
            GLib.source_remove(self.timer_id)
            self.timer_id = None
        self.lbl_timer.set_text("00:00:00")
        self._append_sys("Aufnahme gestoppt.")

    def _update_timer(self):
        if not self.recorder_pid:
            return False
        if self.rec_paused:
            elapsed = self.rec_offset
        else:
            elapsed = self.rec_offset + (time.time() - self.rec_start)
        h = int(elapsed // 3600)
        m = int((elapsed % 3600) // 60)
        s = int(elapsed % 60)
        self.lbl_timer.set_text(f"{h:02d}:{m:02d}:{s:02d}")
        return True

    def _on_play_last(self, *args):
        f = letzte_aufnahme()
        if f:
            subprocess.Popen(["xdg-open", str(f)])
            self._append_sys(f"Oeffne: {f.name}")
        else:
            self._append_sys("Keine Aufnahme gefunden.")

    # ── Einstellungen anwenden ──
    def _on_apply(self, *args):
        s = load_settings()
        htype = self.cmb_host.get_active_id() or "local"
        entry = self._host_entry(htype)
        if entry is not None and not normalize_url(entry.get_text()):
            self._append_sys(
                f"Bitte zuerst die {self._host_label(htype)}-URL eintragen.")
            return

        # Host zuerst, damit Modellrefresh den neuen nutzt
        new_host = self._get_active_host()
        old_host = s.get("ollama_host", OLLAMA_DEFAULT).rstrip("/")
        s["ollama_host"] = new_host
        s["host_type"] = htype
        for key, ent in (("colab_url", self.ent_colab),
                         ("cloudflare_url", self.ent_cloudflare)):
            url = normalize_url(ent.get_text())
            if url:
                s[key] = url
                if ent.get_text() != url:
                    ent.set_text(url)

        # Gewaehltes Modell VOR dem Refresh merken, dann gegen die Liste
        # des (neuen) Hosts pruefen – sonst bleibt base_model evtl. auf
        # einem Modell stehen, das der Host gar nicht hat.
        wanted = self.cmb_model.get_active_text() or s.get("base_model")
        host_changed = new_host != old_host
        if host_changed:
            self._append_sys(f"Host gewechselt: {self._host_label(htype)} ({new_host})")
        host, models, ok, model, found = self._refresh_models(prefer=wanted)
        if not ok:
            if host_changed:
                # Host merken, aber Modell nicht anfassen: Liste unbekannt
                save_settings(s)
                self.settings = s
            self._append_sys(
                "Keine Verbindung zum Host! Modell nicht geändert, "
                "Agenten-Modell nicht neu erzeugt.")
            return
        if host_changed:
            self._append_sys(f"Verbunden! {len(models)} Modelle verfügbar.")
        if not found:
            self._append_sys(
                f"Modell '{wanted}' gibt es auf diesem Host nicht – "
                f"verwende '{model}'.")

        # Nur schreiben, was in DIESEM Fenster geaendert wurde. Werte, die
        # inzwischen anderswo gespeichert wurden, bleiben erhalten (F20/F39).
        neu = {"ollama_host": new_host, "host_type": htype}
        for key in ("colab_url", "cloudflare_url"):
            if s.get(key):
                neu[key] = s[key]
        if model:
            neu["base_model"] = model
        mode = self.cmb_mode.get_active_id()
        if mode:
            neu["goose_mode"] = mode
        temp = self.cmb_temp.get_active_text()
        if temp:
            neu["temperature"] = float(temp)
        ctx = self.cmb_ctx.get_active_text()
        if ctx:
            neu["num_ctx"] = int(ctx)
        for key, sw in self.switches.items():
            neu[key] = sw.get_active()
        neu["speech_output_enabled"] = self.speech_output.get_active()

        force = ("ollama_host", "host_type", "base_model") if host_changed else ()
        s, fremd = merge_settings(load_settings(), self.settings, neu, force)
        save_settings(s)
        self.settings = s
        if fremd:
            self._felder_aus_einstellungen(fremd)
            namen = {"goose_mode": "Modus", "temperature": "Temp", "num_ctx": "Ctx"}
            self._append_sys(
                "Inzwischen anderswo geändert und beibehalten: "
                + ", ".join(namen.get(k, k) for k in fremd))
        model = s.get("base_model", model)
        temp = s.get("temperature", temp)
        ctx = s.get("num_ctx", ctx)

        # Agenten-Modell auf dem aktiven Host (lokal ODER Tunnel) neu bauen
        self._rebuild_modelfile(s, new_host)

        env_mode = s.get("goose_mode", "approve")
        if not s.get("terminal_erlaubt", True):
            env_mode = "chat"
        elif not s.get("shell_rechte", True):
            env_mode = "approve"
        os.environ["GOOSE_MODE"] = env_mode

        self._append_sys(
            f"Gespeichert: {model} | {env_mode} | "
            f"T={temp} Ctx={ctx} | {self._host_label(htype)}")

    def _rebuild_modelfile(self, s, host=None):
        host = (host or s.get("ollama_host") or OLLAMA_DEFAULT).rstrip("/")
        base = s.get("base_model", "qwen2.5:3b")
        if base.split(":")[0] == AGENT_MODEL:
            self._append_sys(
                f"'{base}' ist selbst das Agenten-Modell – "
                "kein Neubau (FROM ki-agent waere rekursiv).")
            return
        ctx = s.get("num_ctx", 16384)
        temp = s.get("temperature", 0.2)

        lines = [f"FROM {base}"]
        lines.append(f"PARAMETER num_ctx {ctx}")
        lines.append(f"PARAMETER temperature {temp}")

        system_parts = []
        if REGELN.exists():
            system_parts.append(REGELN.read_text().strip())

        scope_text = ""
        if SCOPE.exists():
            scope_text = SCOPE.read_text().strip()

        scope_section = "AUTORISIERTE ZIELE:\n"
        if s.get("internet_erlaubt", True) and scope_text:
            scope_section += scope_text
        else:
            scope_section += "(Kein Internetzugriff)"
        system_parts.append(scope_section)

        if s.get("maussteuerung_enabled", False):
            system_parts.append(
                "MAUSSTEUERUNG: Aktiviert. Du darfst xdotool verwenden.")
        if WERKZEUGE.exists():
            system_parts.append(WERKZEUGE.read_text().strip())

        system = "\n\n".join(system_parts)
        lines.append(f'SYSTEM """{system}"""')

        MODELFILE.write_text("\n".join(lines) + "\n")

        # ollama create gegen genau den Host, dessen Modellliste geprueft
        # wurde (OLLAMA_HOST), im Hintergrund, damit die GUI nicht haengt.
        def work():
            env = os.environ.copy()
            env["OLLAMA_HOST"] = host
            try:
                r = subprocess.run(
                    ["ollama", "create", AGENT_MODEL, "-f", str(MODELFILE)],
                    capture_output=True, text=True, timeout=120, env=env,
                )
                if r.returncode == 0:
                    msg = f"Agenten-Modell '{AGENT_MODEL}' aus {base} erzeugt ({host})."
                else:
                    err = (r.stderr or r.stdout).strip().splitlines()
                    msg = (f"ollama create fehlgeschlagen ({host}): "
                           f"{err[-1] if err else r.returncode}")
            except FileNotFoundError:
                msg = "ollama-CLI nicht gefunden – Agenten-Modell nicht erzeugt."
            except subprocess.TimeoutExpired:
                msg = "ollama create: Zeitlimit (120 s) überschritten."
            GLib.idle_add(self._append_sys, msg)

        threading.Thread(target=work, daemon=True).start()

    # ── Drucken: Chatverlauf als HTML ──
    def _chat_messages(self):
        """Chat-Puffer anhand der Tags in [(rolle, text)] zerlegen."""
        buf = self.chat_buf
        it = buf.get_start_iter()
        msgs = []
        while not it.is_end():
            nxt = it.copy()
            if not nxt.forward_to_tag_toggle(None):
                nxt = buf.get_end_iter()
            text = buf.get_text(it, nxt, True)
            names = {t.props.name for t in it.get_tags()}
            if "sys" in names:
                for line in text.splitlines():
                    line = line.strip()
                    if line:
                        msgs.append(["sys", line.removeprefix("[System]").strip()])
            elif "user" in names:
                msgs.append(["user", ""])
            elif "ai" in names:
                msgs.append(["ai", ""])
            elif msgs and msgs[-1][0] in ("user", "ai"):
                msgs[-1][1] += text
            elif text.strip():
                msgs.append(["text", text])
            it = nxt
        return [(r, t.strip("\n")) for r, t in msgs]

    @staticmethod
    def _md_to_html(text):
        """Minimal-Markdown: ```Codebloecke```, `inline`, **fett**."""
        out = []
        for n, part in enumerate(text.split("```")):
            if n % 2:
                first, sep, rest = part.partition("\n")
                body = rest if sep and re.fullmatch(r"[\w+#.-]{0,20}", first.strip()) else part
                out.append("<pre><code>" + html.escape(body.strip("\n")) + "</code></pre>")
            else:
                esc = html.escape(part)
                esc = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", esc)
                esc = re.sub(r"\*\*([^*\n]+)\*\*", r"<strong>\1</strong>", esc)
                out.append(esc.strip("\n").replace("\n", "<br>\n"))
        return "\n".join(x for x in out if x)

    def _chat_html(self):
        now = datetime.now().strftime("%d.%m.%Y %H:%M")
        model = self.cmb_model.get_active_text() or self.settings.get("base_model", "?")
        host = self._host_label()
        names = {"user": "Du", "ai": "KI", "sys": "System", "text": ""}
        rows = []
        for role, text in self._chat_messages():
            body = html.escape(text) if role == "sys" else self._md_to_html(text)
            who = names[role]
            label = f'<div class="who">{who}</div>' if who else ""
            rows.append(f'<div class="msg {role}">{label}<div class="body">{body}</div></div>')
        if not rows:
            rows.append('<p class="empty">Kein Chatverlauf vorhanden.</p>')
        return f"""<!DOCTYPE html>
<html lang="de"><head><meta charset="utf-8">
<title>AnTiNeTz Eye Chat – Chatverlauf {html.escape(now)}</title>
<style>
  body {{ font-family: "DejaVu Sans", Arial, sans-serif; font-size: 11pt;
         color: #111; max-width: 820px; margin: 24px auto; padding: 0 16px; }}
  header {{ border-bottom: 3px solid #e63946; margin-bottom: 18px; padding-bottom: 8px; }}
  h1 {{ color: #e63946; letter-spacing: 3px; font-size: 18pt; margin: 0 0 6px; }}
  .meta {{ color: #555; font-size: 9.5pt; }}
  .meta b {{ color: #111; }}
  .msg {{ margin: 0 0 10px; padding: 8px 12px; border-left: 4px solid #ccc;
          border-radius: 3px; page-break-inside: avoid; }}
  .who {{ font-weight: 700; font-size: 9pt; text-transform: uppercase;
          letter-spacing: 1px; margin-bottom: 3px; }}
  .user {{ border-color: #e63946; background: #fff3f4; }}
  .user .who {{ color: #c1121f; }}
  .ai {{ border-color: #0288d1; background: #f2f9fd; }}
  .ai .who {{ color: #0277bd; }}
  .sys {{ border-color: #bbb; color: #666; font-style: italic; font-size: 9.5pt;
          padding: 3px 12px; }}
  .sys .who {{ display: none; }}
  pre {{ background: #f4f4f4; border: 1px solid #ddd; padding: 8px; overflow-x: auto;
         white-space: pre-wrap; font-style: normal; }}
  code {{ font-family: "DejaVu Sans Mono", monospace; font-size: 9.5pt; }}
  :not(pre) > code {{ background: #eee; padding: 0 3px; border-radius: 2px; }}
  .empty {{ color: #888; }}
  .print-btn {{ float: right; background: #e63946; color: #fff; border: 0;
                padding: 6px 14px; border-radius: 4px; cursor: pointer; font-weight: 700; }}
  footer {{ margin-top: 24px; color: #999; font-size: 8.5pt; border-top: 1px solid #ddd;
            padding-top: 6px; }}
  @media print {{ .print-btn {{ display: none; }} body {{ margin: 0; }} }}
</style></head><body>
<header>
  <button class="print-btn" onclick="window.print()">🖨 Drucken</button>
  <h1>ANTINETZ · EYE CHAT</h1>
  <div class="meta">Chatverlauf vom <b>{html.escape(now)}</b> &nbsp;·&nbsp;
    Modell: <b>{html.escape(model)}</b> &nbsp;·&nbsp; Quelle: <b>{html.escape(host)}</b></div>
</header>
{chr(10).join(rows)}
<footer>Erstellt mit AnTiNeTz Eye Chat</footer>
</body></html>
"""

    def _on_print(self, *args):
        try:
            fd, path = tempfile.mkstemp(prefix="antinetz-chat-", suffix=".html")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(self._chat_html())
        except OSError as e:
            self._append_sys(f"Druckansicht konnte nicht erstellt werden: {e}")
            return
        try:
            subprocess.Popen(["xdg-open", path], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self._append_sys(f"Druckansicht im Browser geöffnet: {path}")
        except FileNotFoundError:
            self._append_sys(f"xdg-open fehlt – Datei manuell öffnen: {path}")


def main():
    # Gtk.Application sorgt fuer EINE Instanz je Installationsordner: ein zweiter
    # Start holt das laufende Fenster nach vorn, statt ein altes zweites Fenster
    # zu oeffnen, das bei „Anwenden“ fremde Werte zurueckschreiben koennte.
    app = Gtk.Application(application_id=app_id(),
                          flags=Gio.ApplicationFlags.FLAGS_NONE)

    def activate(a):
        for w in a.get_windows():
            if isinstance(w, EyeChat):
                w.deiconify()
                w.present()
                w._append_sys("Eye Chat läuft bereits – dieses Fenster wird benutzt.")
                return
        win = EyeChat()
        a.add_window(win)

    app.connect("activate", activate)
    return app.run([sys.argv[0]])


if __name__ == "__main__":
    sys.exit(main())

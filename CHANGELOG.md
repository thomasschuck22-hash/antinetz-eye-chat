# Änderungen

Versionen werden fortlaufend gezählt (1.0, 1.1, 1.2 …). Jede Version ist als Git-Tag
(`v1.0`, `v1.1`, …) und als GitHub-Release erhalten; ältere Stände bleiben abrufbar:

```bash
git checkout v1.2
```

## 1.6 – 2026-12-23

- **Nur ein Eye Chat je Installationsordner** (Gtk.Application): ein zweiter Start holt das
  laufende Fenster nach vorn
- **„Anwenden“ schreibt nur Geändertes**: Werte, die inzwischen anderswo gespeichert wurden,
  bleiben erhalten; die Felder werden angeglichen und das Panel nennt sie (behebt F20/F39)
- **„Autonom“ nur mit Bestätigung**, Modusanzeige in der Statuszeile (rot bei „Autonom“),
  Warnung beim Start, wenn nicht „Freigabe“ gespeichert ist; Standard ist jetzt „Freigabe“
- **Modellfähigkeiten über `/api/show`**: Denkmodus nur bei Modellen, die ihn haben; Modelle
  ohne Werkzeuge nehmen gleich den Ersatzweg statt einen Fehler zu liefern
- **Tempo und Kontext** der letzten Antwort in der Statuszeile, Warnung ab ca. 80 % Kontext
- **Tests** (`tests/`) und GitHub Actions für Syntaxprüfung und Tests bei jedem Push
- Schließen-Knopf beendet über die Anwendung statt `Gtk.main_quit`

## 1.5 – 2026-12-23

- **Anleitung** im Repo: `docs/Eye_Chat_Anleitung.html` (Installation, Bedienung, Suche, Fehlerprotokoll)
- **🧠 Gedanken**: Seitenfenster mit dem Gedankenverlauf der KI – Denkschritte des Modells
  (Ollama-Feld `thinking` bzw. `<think>`-Blöcke), jeder Werkzeugaufruf mit Argumenten und
  jedes Ergebnis, live mitlaufend; Speichern als Textdatei in `gedanken/`. Solange das
  Fenster offen ist, fragt Eye Chat den Denkmodus an (`think: true`); Modelle ohne
  Denkmodus antworten dann normal (automatischer zweiter Versuch ohne `think`)
- `<think>`-Blöcke landen nicht mehr im Chat, sondern im Seitenfenster
- **⏰ Wach halten**: Lebenszeichen an den Ollama-Server in einstellbaren Abständen
  (`keepalive_intervall`, Standard 120 s) – hält das Modell geladen – und Standby-Sperre
  über logind, solange Eye Chat läuft (fällt beim Beenden automatisch weg)
- Beide Schalter merken ihren Zustand (`gedanken_fenster`, `keepalive_enabled`)

## 1.4 – 2026-12-23

- Datei-Werkzeug im Chat (Schalter „Dateien“): Ordner auflisten, Ordner anlegen, Dateien
  verschieben – nur im eigenen Home-Ordner, keine versteckten Ordner (z. B. `~/.ssh`),
  kein Löschen, nie überschreiben (Namenszusatz „(2)“), ein Freigabe-Dialog für alle
  Verschiebungen einer Aufgabe
- Benutzerordner (Bilder, Dokumente …) aus `user-dirs.dirs` werden der Anfrage angehängt
- Ersatzweg für Werkzeugaufrufe: bleibt die Antwort leer, beschreibt Eye Chat die Werkzeuge
  im Text und liest `<tool_call>`-Blöcke selbst aus (manche Ollama-Versionen verschlucken
  gültige Aufrufe von qwen3)

## 1.3 – 2026-12-22

- Maussteuerung im Chat: Werkzeug `maus` (xdotool) bei eingeschaltetem „Maus“-Schalter,
  Freigabe-Dialog im Modus „Freigabe“, aktuelle Bildschirmmaße in der Anfrage
- `think: false` für qwen3-Modelle bei Werkzeug-Anfragen; fehlende `aktion` mit x/y gilt als
  Bewegen
- Versionsnummer in der Startmeldung
- README: persönliche Clone-URL durch Platzhalter `<BENUTZER>` ersetzt

## 1.2 – 2026-12-22

- Knopf „🤖 Agent“: übergibt die Eingabe an Goose (`goose run`) in einem eigenen Terminal
- Verbindungswächter: Abbruch und Wiederkehr des Hosts werden im Panel gemeldet
- Modell bleibt 30 Minuten im Speicher (`keep_alive`)

## 1.1 – 2026-12-22

- Modellliste wird alle 5 Sekunden im Hintergrund mit dem Host abgeglichen

## 1.0 – 2026-12-22

- Erste Veröffentlichung: Augenfenster, Ausgabe-Panel, Hosts Lokal/Colab/Cloudflare,
  „Anwenden“ mit Modellabgleich, „Drucken“ als HTML

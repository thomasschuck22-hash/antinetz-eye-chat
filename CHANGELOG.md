# Änderungen

Versionen werden fortlaufend gezählt (1.0, 1.1, 1.2 …). Jede Version ist als Git-Tag
(`v1.0`, `v1.1`, …) und als GitHub-Release erhalten; ältere Stände bleiben abrufbar:

```bash
git checkout v1.2
```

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

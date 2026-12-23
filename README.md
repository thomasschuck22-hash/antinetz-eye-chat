# AnTiNeTz Eye Chat

Ein augenförmiges, rahmenloses GTK3-Chatfenster für lokale und entfernte
[Ollama](https://ollama.com)-Modelle – im Schwarz-Rot-Design, mit Streaming-Antworten,
Spracheingabe, Vorlesen, Bildschirmaufnahme und Druckansicht.

Autor: **Thomas Fischer AnTiNeTz in cooperation mit Claude Desktop**
Lizenz: [MIT](LICENSE) – kostenlos nutzbar, veränderbar und weitergebbar.

## Funktionen

- Fenster in Augenform (Cairo, transparenter Hintergrund, Fensterform per Shape-Maske)
- **Griffleiste** (0,5 cm) oben am Auge und Kopfbereich zum Verschieben,
  **„_“** minimiert, **„✕“** schließt
- **Ausgabe-Panel unter dem Auge**: Chatverlauf und Meldungen; ein-/ausrollbar,
  eingerollt zeigt die Leiste **„● neu“**, sobald neue Ausgabe da ist
- Chat mit Ollama (`/api/chat`, Streaming), Auswahl von Modell, Temperatur und Kontextgröße
- Drei Modellquellen: **Lokal** (`127.0.0.1:11434`), **Colab GPU** (Tunnel-URL) und
  **Cloudflare Tunnel** (z. B. `cloudflared tunnel --url http://localhost:11434`)
- **„✔ Anwenden“** speichert die Einstellungen, gleicht das Modell mit der Modellliste
  des aktiven Hosts ab und erzeugt dort das Agenten-Modell `ki-agent` (siehe unten)
- **„🖨 Drucken“**: Chatverlauf als HTML-Druckansicht im Standardbrowser
- **„🤖 Agent“**: übergibt den Text im Eingabefeld als Aufgabe an den Agenten
  [Goose](https://github.com/block/goose) (`goose run`). Goose läuft in einem eigenen
  Terminalfenster (`x-terminal-emulator`), führt dort Befehle aus und fragt im Modus
  „Freigabe“ vor jedem Befehl nach. Mitgegeben werden der aktive Host sowie
  `regeln.txt`, `ethik.txt` und `scope.txt` als zusätzliche Systemanweisung.
  „Senden“ dagegen ist reiner Chat: das Modell antwortet nur, es führt nichts aus.
- **Maussteuerung im Chat**: Ist der Schalter **„Maus“** an, darf das Modell über
  „Senden“ Maus und Tastatur steuern (Ollama-Werkzeug `maus`, ausgeführt mit `xdotool`:
  bewegen, klicken, tippen, Tasten, scrollen, Fenster fokussieren). Im Modus
  **„Freigabe“** fragt Eye Chat vor jeder Aktion nach, im Modus „Autonom“ nicht, im Modus
  „Nur Chat“ ist das Werkzeug aus. Die aktuellen Bildschirmmaße (`xrandr`) werden der
  Anfrage angehängt, damit das Modell keine Koordinaten rät. Jede Aktion steht im Panel.
- **Dateien ordnen im Chat**: Ist der Schalter **„Dateien“** an, kann das Modell über „Senden“
  Ordner auflisten, Ordner anlegen und Dateien verschieben, z. B. „sortiere meinen
  Download-Ordner in Bilder, Dokumente …“. Erlaubt ist nur der eigene Home-Ordner ohne
  versteckte Ordner; gelöscht oder überschrieben wird nie. Im Modus „Freigabe“ zeigt ein
  Dialog alle geplanten Verschiebungen auf einmal.
- **Verbindungswächter**: Eye Chat prüft den Host alle 5 Sekunden und meldet im Panel,
  wenn die Verbindung abbricht (z. B. Colab-Laufzeit beendet) und wann sie wiederkommt.
  Chat-Anfragen halten das Modell 30 Minuten im Speicher (`keep_alive`).
- **„🧠 Gedanken“**: Seitenfenster neben dem Auge mit dem Gedankenverlauf der KI –
  Denkschritte des Modells (bei Modellen mit Denkmodus wie qwen3, deepseek-r1), jeder
  Werkzeugaufruf und jedes Ergebnis, live. „💾 Speichern“ legt eine Textdatei in
  `gedanken/` ab. Ist das Fenster offen, wird der Denkmodus angefragt (`think: true`).
- **„⏰ Wach halten“**: schickt alle `keepalive_intervall` Sekunden (Standard 120) ein
  Lebenszeichen an den Ollama-Server, das das Modell geladen hält, und sperrt den Standby
  des PCs (logind-Inhibitor), solange Eye Chat läuft.
- **Sicherer Modus**: Nur ein Eye Chat je Installationsordner – ein zweiter Start holt das
  laufende Fenster nach vorn. „✔ Anwenden“ schreibt nur Felder, die in diesem Fenster
  geändert wurden; anderswo gespeicherte Werte bleiben und werden angezeigt. „Autonom“
  lässt sich nur nach einem Bestätigungsdialog wählen, der aktive Modus steht in der
  Statuszeile (rot bei „Autonom“), und beim Start warnt Eye Chat, wenn nicht „Freigabe“
  gespeichert ist.
- **Modellfähigkeiten und Tempo**: Eye Chat fragt Ollama (`/api/show`), ob ein Modell denken
  und Werkzeuge nutzen kann, und richtet die Anfrage danach aus. Die Statuszeile zeigt
  Token pro Sekunde und den belegten Kontext der letzten Antwort; ab ca. 80 % warnt das Panel.
- Optional: Spracheingabe (whisper.cpp, lokal), Antworten vorlesen (Speech Dispatcher),
  Bildschirmaufnahme (recordmydesktop)

## Abhängigkeiten

Pflicht:

- Linux mit **X11** und einem Compositing-Fenstermanager (für Transparenz und Augenform;
  unter Wayland wird die Fensterform nicht unterstützt)
- Python ≥ 3.9 mit **PyGObject** und **pycairo**, **GTK 3**
- **Ollama** – lokal oder über einen Tunnel erreichbar; die `ollama`-CLI wird für
  „Anwenden“ (Agenten-Modell erzeugen) benötigt

Optional:

| Funktion | Programm | Debian/Kali-Paket |
|---|---|---|
| Spracheingabe | `whisper-cli` (whisper.cpp) + GGML-Modelldatei | whisper.cpp selbst bauen |
| Mikrofonaufnahme | `pw-record` | `pipewire-bin` |
| Antwort vorlesen | `spd-say` | `speech-dispatcher` |
| Bildschirmaufnahme | `recordmydesktop` | `recordmydesktop` |
| Druckansicht / Aufnahme öffnen | `xdg-open` | `xdg-utils` |

## Installation

```bash
sudo apt install python3 python3-gi python3-gi-cairo python3-cairo gir1.2-gtk-3.0 xdg-utils
```

```bash
git clone https://github.com/<BENUTZER>/antinetz-eye-chat.git ~/antinetz-eye-chat
```

```bash
python3 ~/antinetz-eye-chat/ki-chat.py
```

Startmenü-Eintrag (Pfad in der Vorlage ersetzen):

```bash
sed "s|PFAD_ZU|$HOME/antinetz-eye-chat|" ~/antinetz-eye-chat/antinetz-eye-chat.desktop > ~/.local/share/applications/antinetz-eye-chat.desktop
```

## Konfiguration

Alle Dateien liegen standardmäßig **neben `ki-chat.py`**; Aufnahmen landen im Ordner
`aufnahmen/` eine Ebene darüber. Beides lässt sich per Umgebungsvariable umstellen:

| Variable | Bedeutung | Standard |
|---|---|---|
| `ANTINETZ_EYE_DIR` | Ordner mit `einstellungen.json`, `Modelfile`, `regeln.txt` … | Ordner des Skripts |
| `ANTINETZ_EYE_BASE` | Basisordner, darin `aufnahmen/` | übergeordneter Ordner |

```bash
ANTINETZ_EYE_DIR=~/.config/antinetz-eye-chat python3 ki-chat.py
```

`einstellungen.json` wird beim ersten „Anwenden“ angelegt. Wichtige Schlüssel:
`ollama_host`, `host_type` (`local`/`colab`/`cloudflare`), `colab_url`, `cloudflare_url`,
`base_model`, `temperature`, `num_ctx`, `goose_mode`, `panel_open`,
`gedanken_fenster`, `keepalive_enabled`, `keepalive_intervall` (Sekunden, 30–1800),
`speech_model_path` (GGML-Datei für whisper.cpp), `aufnahme_pfad` (zusätzlicher
Suchordner für „▶ Letzte“, Standard `~/Videos`).

Für das Agenten-Modell werden – falls vorhanden – `regeln.txt`, `scope.txt` und
`werkzeuge.txt` aus demselben Ordner in den `SYSTEM`-Prompt des `Modelfile` übernommen.
Der Knopf „⚙ Einstellungen“ startet ein optionales, separates Programm
`ki-einstellungen.py` im selben Ordner; es ist nicht Teil dieses Repos.

> **Achtung:** „✔ Anwenden“ führt `ollama create ki-agent` auf dem **aktiven Host** aus und
> überschreibt dort ein vorhandenes Modell namens `ki-agent`.

Diese Dateien sind per `.gitignore` ausgeschlossen, weil sie persönliche Daten
(z. B. Tunnel-URLs) enthalten können: `einstellungen.json`, `Modelfile`, `regeln.txt`,
`scope.txt`, `werkzeuge.txt`, `aufnahmen/`, `gedanken/`.

### Tunnel-URL eintragen

Host-Auswahl auf „Colab GPU“ oder „Cloudflare Tunnel“ stellen, URL eintragen und
**Enter** drücken – die Modellliste wird sofort vom Tunnel geladen. URLs ohne Schema
werden als `https://` behandelt; für einen unverschlüsselten Host `http://` mit angeben.

## Bekannte Einschränkungen

- **Goose nutzt einen eigenen Host:** Der Agent (Goose) liest `OLLAMA_HOST` aus
  `~/.config/goose/config.yaml`. Eye Chat ändert diese Datei **nicht**. Nach einem
  Wechsel der Tunnel-URL dort ggf. von Hand anpassen, sonst spricht Goose weiter mit der
  alten Adresse.
- **Colab trennt trotzdem:** Die Abfragen alle 5 Sekunden und die Lebenszeichen von
  „⏰ Wach halten“ laufen über den Tunnel zum Ollama-Server, zählen für Colab aber nicht
  als Aktivität im Notebook. „Wach halten“ verhindert nur, dass der eigene PC (und damit
  der Browser-Tab mit Colab) in den Standby geht; Colabs eigene Inaktivitäts- und
  Laufzeitgrenzen bleiben. Zuklappen des Laptops wird nicht gesperrt.
- **Denkmodus mit Werkzeugen:** Bei offenem Gedanken-Fenster denkt qwen3 auch bei
  Werkzeug-Anfragen; das dauert länger. Ohne Fenster bleibt `think: false`.
- **Werkzeuge (Maus, Dateien) brauchen ein werkzeugfähiges Modell:** getestet mit `qwen3:8b` und
  `qwen2.5:7b`. Mistral ruft das Werkzeug nicht auf. Bei qwen3 schaltet Eye Chat den
  Denkmodus für diese Anfragen ab (`think: false`), sonst bleibt die Antwort leer.
- **Agent-Punkt:** Der grüne Punkt „Agent“ zeigt nur, dass irgendwo ein Goose-Prozess
  läuft, nicht, dass Eye Chat mit ihm verbunden ist.
- Kostenlose `trycloudflare.com`-Adressen ändern sich bei jedem Tunnel-Neustart und
  müssen dann neu eingetragen werden.
- Nur X11 (Fensterform und Verschieben über den Fenstermanager).
- „Drucken“ erzeugt eine HTML-Datei in `/tmp` und öffnet sie im Browser; gedruckt wird
  dort über den Knopf oder `Strg+P` (kein direkter GTK-Druckdialog).
- Die Druckansicht nennt als „Quelle“ den Host, der beim Drucken gewählt ist.

## Bereits behobene Fehler

- **Modell nach Quellwechsel nicht angeglichen:** Nach einem Wechsel der Modellquelle blieb
  bei „Anwenden“ das alte Modell gespeichert, auch wenn der neue Host es nicht hatte.
  Jetzt wird die Modellliste des aktiven Hosts geladen, das gewählte Modell geprüft und
  bei Bedarf ein vorhandenes Modell übernommen (mit Hinweis im Panel).
- **Chat im Auge zu eng:** Der Chatverlauf hatte in der Augenform kaum Platz. Er liegt jetzt
  in einem ein-/ausrollbaren **Panel unter dem Auge**.
- **Fehlendes Minimieren:** Neuer Knopf **„_“** im Kopfbereich.
- **Fenster schwer verschiebbar:** Neue **Griffleiste** (0,5 cm) oben am Auge.
- **Falsches Startmodell:** War das gespeicherte Modell auf dem Host nicht vorhanden, wurde
  beim Start das alphabetisch erste Modell (z. B. `ki-agent`) gewählt, die Meldung nannte
  aber das gespeicherte. Jetzt gilt dieselbe Auswahl-Logik wie beim Host-Wechsel, und das
  Panel meldet die Abweichung. Ist der Host offline, bleibt das gespeicherte Modell stehen.
- **Später geladene Modelle fehlten:** Die Modellliste wurde nur beim Start, bei Enter im
  URL-Feld, beim Host-Wechsel und bei „Anwenden“ geladen. Lud man danach Modelle auf den
  Server (z. B. `ollama pull` in Colab), fehlten sie im Auswahlfeld. Jetzt gleicht Eye Chat die
  Liste alle 5 Sekunden im Hintergrund ab, ohne die GUI zu blockieren, behält die Auswahl und
  meldet neue Modelle im Panel.

- **Chat führte keine Aufgaben aus:** „Senden“ schickt Text nur an Ollama; Befehle wie
  „räum meinen Download-Ordner auf“ wurden beantwortet, aber nicht ausgeführt. Neuer Knopf
  **„🤖 Agent“** übergibt die Aufgabe an Goose, der sie mit Freigabe im Terminal ausführt.

- **Maus ließ sich nicht steuern:** „Senden“ war reiner Chat ohne Werkzeuge. Jetzt bekommt
  das Modell bei eingeschaltetem „Maus“-Schalter das Werkzeug `maus`, mit Freigabe-Dialog.

- **Chat konnte keine Dateien ordnen:** Neues Datei-Werkzeug (Version 1.4).
- **Leere Antworten bei Werkzeug-Anfragen:** Ollama 0.40 verschluckt teils gültige
  Werkzeugaufrufe von qwen3; Eye Chat weicht dann auf Aufrufe im Text aus.
- **Modus sprang auf „Autonom“ zurück (1.6):** Ein noch offenes älteres Fenster schrieb bei
  „Anwenden“ seine alten Werte zurück. Jetzt gibt es nur ein Fenster, „Anwenden“ schreibt
  nur Geändertes, und „Autonom“ braucht eine Bestätigung.
- **Fehler bei Modellen ohne Werkzeuge (1.6):** Ollama lehnte die Anfrage mit „does not
  support tools“ ab. Jetzt nimmt Eye Chat für solche Modelle gleich den Ersatzweg.

## Anleitung

Die ausführliche Installations- und Bedienungsanleitung mit Suchfunktion, Stichwortverzeichnis und Fehlerprotokoll (Ursache und Lösung) liegt unter [docs/Eye_Chat_Anleitung.html](docs/Eye_Chat_Anleitung.html). Im Browser öffnen; sie funktioniert ohne Internet. Pfade stehen dort als Platzhalter (`<KI_MODULE>`, `<BENUTZER>`).

## Versionen

Aktuelle Version: **1.6**. Alle Versionen mit ihren Änderungen stehen in
[CHANGELOG.md](CHANGELOG.md); jede ist als Git-Tag und GitHub-Release erhalten.

## Tests

```bash
python3 -m pytest -q tests          # braucht python3-gi und GTK 3
```

Bei jedem Push laufen Syntaxprüfung und Tests automatisch über GitHub Actions
(`.github/workflows/tests.yml`).

## Lizenz

MIT – siehe [LICENSE](LICENSE). Copyright © 2026 Thomas Fischer AnTiNeTz.

# python-dreame-client

*[English version](README.md)*

Inoffizielle Python-Bibliothek mit Kommandozeilenprogrammen für Dreame-Saugroboter,
die in der App **Dreamehome** angemeldet sind: Status abfragen und Grundbefehle senden.

**Basiert auf [dreame-vacuum](https://github.com/Tasshack/dreame-vacuum) von Tasshack**, der
Integration für Home Assistant. Von dort stammen das Wissen über das Protokoll, die IDs,
Wertenamen, Modelldaten und das Format der Karten. Diese Bibliothek ist ein kleinerer,
eigenständiger Client für die Nutzung ohne Home Assistant. Tasshack hat sie weder gemacht noch
betreut sie, melde Probleme damit deshalb bitte [hier](#probleme-melden).

**Entstanden vor allem für [Cleanfish](https://github.com/hkirn/cleanfish)**, eine inoffizielle App
für Telefone mit Sailfish OS. Sie zeigt Status und Karte des Roboters, startet und stoppt
Reinigungen und stellt Modus, Saugstufe und Wischfeuchte ein. Welche Funktionen hier dazukommen,
richtet sich nach dem Bedarf der App. Die Bibliothek hängt aber nicht von ihr ab und läuft in
jedem Python-Programm.

- Login, Geräteliste, Status, Verschleißteile
- Start, Pause, Stopp, zurück zur Station, Orten
- Reinigungsmodus und Saugstufe einstellen
- Karte mit Räumen lesen und als Zeichnung speichern
- Häufigkeit der Moppwäsche einstellen, Station entleeren, waschen und trocknen lassen
- Letzte Reinigungen mit ihren Karten lesen
- Asynchron, nur eine direkte Abhängigkeit (`httpx`), kein Home Assistant
- Das Passwort muss nicht gespeichert werden: Die Anmeldung wird über Tokens erneuert

> **Keine Verbindung zu Dreame.** Der Hersteller dokumentiert die Schnittstelle
> nicht. Dreame kann sie jederzeit ändern oder sperren. Nutzung auf eigene Gefahr.

## Unterstützte Geräte

| Gerät | Stand |
|---|---|
| L10s Ultra Gen 2 (`dreame.vacuum.r2469x`, Firmware 4.3.9_1642, Region `eu`) | getestet |
| andere Saugroboter in der Dreamehome-App | nicht getestet; aus dem Originalprojekt sind 771 Modellcodes bekannt, bei 633 davon lässt sich der Reinigungsmodus einstellen. Bei den übrigen erscheint er nur als Rohwert |
| Geräte in der App von Xiaomi Home, MOVA oder Trouver | nicht unterstützt |

Der Roboter wird immer über die Dreame-Cloud angesprochen, einen lokalen Zugriff
gibt es nicht. Die Dreamehome-App blieb neben dieser Bibliothek angemeldet.

**Richte den Roboter zuerst in der Dreamehome-App ein:** Verbinde ihn dort mit dem WLAN und füge
ihn deinem Konto hinzu. Diese Bibliothek kann das nicht, sie findet nur Roboter, die schon im
Konto sind.

## Installation

Python 3.11 oder neuer (bisher mit 3.14 ausgeführt, für 3.11 wurde nur die Syntax geprüft).

```bash
git clone https://github.com/hkirn/python-dreame-client.git
cd python-dreame-client
python3 -m venv .venv
.venv/bin/pip install -e .
```

Das Git-Submodul (etwa 140 MB) wird nur zum Entwickeln gebraucht.

## Kommandozeile

Der erste Aufruf fragt nach Benutzername und Passwort der Dreamehome-App. Ein über
Google oder Apple angelegtes Konto braucht eventuell erst ein Passwort (in der App
festlegen).

### dreame-status

Liest nur.

```console
$ .venv/bin/dreame-status
Robbi (dreame.vacuum.r2469x, firmware 4.3.9_1642)
  State          sweeping and mopping
  Error          none
  Battery        98 %
  Charging       not charging
  Cleaning mode  sweeping and mopping
  Suction        standard
  Cleaned area   5 m²
  Cleaning time  5 min
  Mop station    idle
  Main brush     83 %, 250 h left
  Side brush     75 %, 150 h left
  Filter         66 %, 100 h left
  Sensors        35 %, 10 h left
```

| Option | Bedeutung |
|---|---|
| `--user NAME` | E-Mail-Adresse oder Telefonnummer des Kontos |
| `--region CODE` | Serverregion, Standard `eu`; andere Regionen sind nicht getestet |
| `--save-login` | Anmeldung für die nächsten Aufrufe speichern, siehe [Sicherheit](#sicherheit) |
| `--json` | JSON auf stdout ausgeben, ohne Geräte-ID |
| `--forget-login` | gespeicherte Anmeldung löschen |

### dreame-control

Sendet **einen** Befehl und zeigt drei Sekunden später den Zustand.

```bash
.venv/bin/dreame-control locate
```

| Befehl | Bedeutung |
|---|---|
| `start` | reinigt **alles** mit den aktuellen Einstellungen oder setzt nach einer Pause fort; der Roboter fährt los |
| `clean-rooms IDS` | reinigt nur diese Räume mit den aktuellen Einstellungen, z. B. `clean-rooms 1,3`; die Nummern zeigt `dreame-map`, mit `--repeat 2` wird jeder Raum zweimal gereinigt (bis 3); der Roboter fährt los |
| `pause` | hält die Reinigung an |
| `stop` | beendet die Reinigung, der Roboter bleibt stehen, wo er ist |
| `dock` | beendet die Reinigung, der Roboter fährt zur Station |
| `locate` | gibt einen Ton aus, der Roboter fährt nicht |
| `clean-station` | startet das Programm zum Reinigen der Waschplatte; nur an der Station, **der Roboter fährt eventuell heraus** |
| `continue-washing` | setzt die Moppwäsche nach einer Unterbrechung fort, z. B. bei leerem Wassertank |
| `empty-dust-box` | leert den Staubbehälter in die Station; **laut** |
| `wash-mops`, `dry-mops`, `stop-drying` | wäscht die Mopps, startet oder beendet das Trocknen |
| `reset TEIL` | setzt den Zähler von `main_brush`, `side_brush`, `filter`, `sensors` oder `mop_pad` nach dem Wechsel oder Reinigen auf 100 % zurück; fragt vorher nach, **nicht umkehrbar** |
| `clear-warning` | bestätigt den gemeldeten Hinweis, z. B. die Erinnerung an die Waschplatte |

Die Befehle für die Station werden nur gesendet, wenn der Roboter ohne Aufgabe in ihr steht.
Danach fragt `dreame-control` bis zu 20 Sekunden lang, ob die Station begonnen hat. Meldet der
Roboter das nicht, ist der Exit-Code 1; dann erst nach der Station sehen und danach neu versuchen.

Genauso lassen sich Einstellungen ändern. Der Roboter fährt dabei nicht:

```bash
.venv/bin/dreame-control mode sweeping
```

| Einstellung | Werte |
|---|---|
| `mode` | `sweeping`, `mopping`, `sweeping_and_mopping`, `mopping_after_sweeping` |
| `suction` | `quiet`, `standard`, `strong`, `turbo`; schaltet auch die maximale Saugkraft aus |
| `humidity` | `slightly_dry`, `moist`, `wet`; `wet` wird abgelehnt, wenn die Mopps zu selten gewaschen werden |
| `mop-washing` | wie oft die Mopps während einer Reinigung gewaschen werden: `area:15` (alle 15 m², 10 bis 35), `time:20` (alle 20 min, 10 bis 50) oder `room` (nach jedem Raum). Bei der Feuchte `wet` höchstens 20 |

Sie gelten für die nächste Reinigung. `mode` und `mop-washing` nicht während einer Reinigung ändern.
Solange in der Dreamehome-App **CleanGenius** oder **Einstellungen pro Raum** aktiv
sind, übergeht der Roboter Modus, Saugstufe und Feuchte; `dreame-control` und `dreame-status` zeigen das an.
Exit-Code 1 bedeutet auch, dass der Roboter eine Einstellung angenommen hat, aber noch
den alten Wert meldet.

`--user`, `--region` und `--save-login` wie oben. `--vacuum NAME` wählt den
Roboter aus, wenn das Konto mehrere hat.

Ein Befehl wird nie automatisch wiederholt. Fehlt die Antwort, gilt das Ergebnis
als unklar (Exit-Code 4): Dann erst nach dem Roboter sehen und danach neu versuchen.

Während die Station wäscht, trocknet oder entleert und während der Kartierung kein
`pause` oder `stop` senden. Dafür sind andere Befehle nötig, die noch fehlen.

### dreame-map

```bash
.venv/bin/dreame-map ~/karte.svg
```

Speichert die Karte als Zeichnung (SVG), die sich im Webbrowser öffnen lässt: Räume, Wände,
Station (grün), Roboter (rot) und der Weg der letzten Reinigung (weiß). Der Roboter lädt die
Karte nur hoch, er fährt nicht. `--user`, `--region`, `--save-login` und `--vacuum` wirken
wie oben.

Die Datei zeigt den Grundriss deiner Wohnung und ist nur für den eigenen Benutzer lesbar. Eine
vorhandene Datei wird überschrieben. Nicht an öffentliche Fehlerberichte anhängen.

### dreame-history

```bash
.venv/bin/dreame-history
.venv/bin/dreame-history --map 1 ~/reinigung.svg
```

Zeigt bis zu 30 beendete Reinigungen, die neueste zuerst: Beginn, Fläche, Dauer, Art und Ergebnis.
`--map NUMMER DATEI` speichert die Karte einer Reinigung wie `dreame-map`. `--json` gibt alle
aufgezeichneten Werte ohne den Namen der Kartendatei aus. Die Daten kommen aus der Cloud, der
Roboter wird nicht gefragt. Die übrigen Optionen wirken wie oben.

### Exit-Codes

| Code | Bedeutung |
|---|---|
| 0 | in Ordnung |
| 1 | fehlgeschlagen, z. B. keine Verbindung oder Befehl abgelehnt |
| 2 | Anmeldung abgelehnt (auch bei falschen Optionen) |
| 3 | kein Roboter, Roboter nicht erreichbar oder `--vacuum` fehlt |
| 4 | Befehl gesendet, aber nicht bestätigt |

## Bibliothek

```python
import asyncio
from dreame_client import DreameCloud, DreameError

async def main():
    async with DreameCloud("user@example.org", "password", region="eu") as cloud:
        for vacuum in await cloud.list_vacuums():
            try:
                status = await cloud.get_status(vacuum)
            except DreameError as error:
                print(vacuum.name, "failed:", error)
                continue
            print(vacuum.name, status.state, status.battery)

asyncio.run(main())
```

### DreameCloud

| Methode | Bedeutung |
|---|---|
| `login()` | Zugangsdaten vorab prüfen; die anderen Methoden melden sich selbst an |
| `list_vacuums()` | Liste von `Device` (`id`, `name`, `model`, `firmware`, `online`) |
| `get_status(device)` | `VacuumStatus`, siehe unten; mit `consumables=False` in der halben Zeit |
| `get_consumables(device)` | nur die Verschleißteile, sie ändern sich langsam |
| `get_map(device)` | `VacuumMap`, siehe unten; braucht meist drei Anfragen |
| `get_history(device, limit=30)` | Liste von `Cleaning`, die neueste zuerst |
| `get_cleaning_map(device, cleaning)` | `VacuumMap` dazu, wenn `cleaning.file` gesetzt ist |
| `get_station_tasks(device)` | was die Station gerade kann: Namen aus `STATION_TASKS` (`empty`, `wash`, `dry`, `stop_drying`) |
| `get_properties(device, keys)` | Rohwerte zu Paaren `(siid, piid)` |
| `start`, `pause`, `stop`, `return_to_dock`, `locate` `(device)` | Befehle |
| `clean_rooms(device, rooms, repeat=1)` | einzelne Räume reinigen, angegeben durch `Room.id`; nur wenn die Karte `saved` meldet und der Roboter keine Aufgabe hat |
| `start_station_cleaning(device)` | siehe `can_clean_station(device)`; der Roboter muss an der Station stehen |
| `continue_washing(device)` | setzt fort, wenn `status.station` `paused` ist; `start` passt dann nicht |
| `start_station_task(device, task)` | nur für eine Aufgabe, die `get_station_tasks` gerade genannt hat |
| `wait_for_station_task(device, task, timeout=20)` | danach: `True`, sobald der Roboter den Beginn meldet; liest nur |
| `reset_consumable(device, name)` | setzt einen Zähler auf 100 % zurück; `name` wie in `status.consumables` |
| `set_mop_washing(device, kind, interval)` | Einstellung; `kind` aus `MOP_WASH_KINDS` (`area`, `time`, `room`), siehe `can_set_mop_washing(device.model)` und `mop_wash_limits(device.model, kind, status.wetness)` |
| `clear_warning(device, error_code)` | bestätigt einen Hinweis, wenn `status.clearable` gilt |
| `set_mop_humidity(device, level)` | Einstellung; Namen in `mop_humidity_levels(device.model)` |
| `set_cleaning_mode(device, mode)`, `set_suction(device, level)` | Einstellungen; Namen in `cleaning_modes(device.model)` und `SUCTION_LEVELS` |
| `close()` | Verbindungen schließen; mit `async with` nicht nötig |

### VacuumStatus

Werte, die der Roboter nicht meldet, sind `None`. Unbekannte Nummern erscheinen als
`unknown_<Nummer>`.

| Feld | Inhalt |
|---|---|
| `state` | z. B. `sweeping`, `paused`, `returning`, `washing`, `charging_completed` |
| `error_code`, `error` | Nummer (0 = keiner) und Name des Fehlers oder der Warnung |
| `warning`, `clearable` | es ist nur ein Hinweis; er lässt sich mit `clear_warning` bestätigen |
| `battery` | % |
| `charging` | `charging`, `not_charging`, `charging_completed`, `return_to_charge` |
| `cleaning_mode` | `sweeping`, `mopping`, `sweeping_and_mopping`, `mopping_after_sweeping` |
| `suction` | `quiet`, `standard`, `strong`, `turbo` |
| `max_suction` | der Roboter saugt mit maximaler Kraft statt mit `suction` |
| `mop_humidity`, `wetness` | `slightly_dry`, `moist`, `wet` und der genaue Wert (1 bis 32) |
| `mop_wash_kind`, `mop_wash_interval` | `area` (m²), `time` (min), `room` oder `intelligent`; das Intervall nur bei den ersten beiden |
| `cleangenius`, `room_settings` | aktiv = der Roboter übergeht `cleaning_mode` und `suction` |
| `cleaned_area`, `cleaning_time` | m² und min der laufenden Reinigung; einige Zeit nach dem Ende wieder 0 |
| `station` | was die Station mit den Mopps macht, z. B. `idle`, `washing`, `drying` |
| `task` | `none`, `complete` (alles), `rooms`, `zones`, `spots` oder `other`; bleibt bei einer Pause und während einer Moppwäsche zwischendurch |
| `detergent` | `installed`, `low_detergent` (bald nachfüllen) oder `disabled` |
| `consumables` | Name → `Consumable(percent, hours)` |
| `raw` | `"siid.piid"` → Wert, wie ihn der Roboter sendet |

Alle Namen stehen in [codes.py](src/dreame_client/codes.py).

### Cleaning

| Feld | Inhalt |
|---|---|
| `start`, `minutes`, `area` | Unix-Zeit in s, Dauer, m² |
| `kind` | z. B. `cleaning` (alles), `segment_cleaning` (Räume), `zone_cleaning` |
| `result`, `reason` | `completed`, `interrupted`, `manually_ended`, `failed`; Grund der Unterbrechung |
| `method`, `suction`, `mop` | z. B. `cleangenius`; Saugstufe; ob Mopps angebracht waren |
| `missed` | Räume, die der Roboter nicht erreicht hat: Nummer -> Grund, z. B. `blocked_by_door` |
| `file` | Kartendatei in der Cloud (persönliche Daten) oder `None` |
| `raw` | `"siid.piid"` → aufgezeichneter Wert |

### VacuumMap

Alle Positionen sind in mm in den Koordinaten des Roboters; y wächst nach oben.

| Feld | Inhalt |
|---|---|
| `rooms` | Liste von `Room`: `id`, `name` ("" = keiner), `kind` (z. B. `kitchen`), `number`, `x`, `y` für die Beschriftung, `area` in m² |
| `robot`, `station` | `Position` mit `x`, `y`, `angle` oder `None` |
| `tracks` | Weg des Roboters: Liste von `Track` mit `kind` und `points` |
| `saved` | der Roboter hat die Karte gespeichert und weiß, wo er ist; nur dann lassen sich einzelne Räume reinigen |
| `active` | Nummern der Räume, die gerade gereinigt werden, wenn `status.task` `rooms` ist; sonst die einer früheren Reinigung |
| `missed` | Räume, die der Roboter bei dieser Reinigung nicht erreicht hat: Nummer -> Grund, z. B. `blocked_by_door` |
| `pixels`, `width`, `height` | ein Byte je Bildpunkt: `OUTSIDE`, `FLOOR`, `WALL` oder die `id` eines Raums |
| `grid_size`, `left`, `top`, `rotation` | Größe eines Bildpunkts, Position des ersten, in der App gewählte Drehung |
| `size`, `place(x, y)`, `rows()` | Größe der Zeichnung, Position darin, Zeilen der Bildpunkte; mit Drehung |
| `png(palette)`, `svg()` | Zeichnung mit eigenen Farben oder vollständig |

### Anmeldung behalten

`on_session` wird nach jeder Anmeldung und Erneuerung aufgerufen. Die neue Sitzung
jedes Mal speichern, denn eine Erneuerung kann die alte ungültig machen.

```python
import asyncio, json
from pathlib import Path
from dreame_client import DreameCloud, Session

FILE = Path("session.json")

def save(session):
    FILE.touch(mode=0o600)
    FILE.write_text(json.dumps(session.to_dict()))

async def main():
    session = Session(**json.loads(FILE.read_text())) if FILE.exists() else None
    password = None if session else "password"
    async with DreameCloud("user@example.org", password, session=session, on_session=save) as cloud:
        print([vacuum.name for vacuum in await cloud.list_vacuums()])

asyncio.run(main())
```

### Anfragen beobachten

`on_request` wird nach jedem Versuch mit einer `RequestInfo` aufgerufen (`name`, `seconds`,
`result`, `attempt`), z. B. `set_properties 4.4=1`, `0.41`, `HTTP 200, code 0, robot code 0`,
`1`. Darin stehen keine persönlichen Daten. Anfragen, die nur lesen, werden nach
`read_timeout` (8 s) abgebrochen und bis zu zweimal wiederholt; Anmeldung und Befehle haben
`timeout` (15 s).

### Fehler

Alle Fehler sind Unterklassen von `DreameError`.

| Klasse | Bedeutung |
|---|---|
| `AuthError` | Passwort oder Sitzung abgelehnt; ein abgelehntes Passwort wird nicht erneut gesendet |
| `NoConnectionError` | Server nicht erreichbar |
| `NoAnswerError` | Server erreicht, aber keine rechtzeitige Antwort; ist auch ein `NoConnectionError` |
| `ServerError`, `RateLimitedError` | unbrauchbare Antwort, zu viele Anfragen |
| `RequestError` | die Cloud meldet einen Fehler (`code`) |
| `DeviceUnavailableError` | der Roboter antwortet nicht, z. B. weil er offline ist |
| `CommandError` | der Roboter lehnt den Befehl ab (`code`) |
| `NotSupportedError` | bei diesem Modell nicht einstellbar, nichts gesendet |
| `NotConfirmedError` | Befehl gesendet, aber unklar, ob der Roboter ihn ausführt |

## Sicherheit

- Das Passwort wird abgefragt, nie gespeichert und nie ausgegeben. Es geht als
  gesalzener MD5-Hash über TLS an den Server, weil dieser es so verlangt.
- `--save-login` speichert die Tokens in `~/.config/dreame-client/session.json`,
  lesbar nur für den eigenen Benutzer (Modus 0600), aber **nicht verschlüsselt**.
  Wer die Datei hat, kann den Roboter steuern. `--forget-login` löscht die Datei,
  beendet aber nicht die Sitzung auf dem Server.
- Eine Karte ist der Grundriss der Wohnung. Die Bibliothek speichert und protokolliert sie nicht.
- `Device.id`, `Device.owner`, `Cleaning.file`, die Tokens und `raw` gehören nicht in öffentliche Fehlerberichte.

## Bekannte Grenzen

- Die Modi `sweeping` und `sweeping_and_mopping` und die Saugstufen `quiet` und `standard`
  wurden am echten Roboter eingestellt und mit der App verglichen. Die übrigen Werte
  folgen dem Originalcode.
- Die Daten anderer Modelle stammen aus dem Originalprojekt und wurden nie an einem echten
  Roboter geprüft. Hängt eine Funktion von der Firmware oder von anderen Werten des
  Roboters ab, lässt die Bibliothek sie weg. Ohne angebrachten Mopp kann der angezeigte
  Modus falsch sein.
- `humidity slightly_dry` und `clean-station` wurden am echten Roboter ausprobiert. Zur
  Stationsreinigung verlässt er die Station, auch während er die Mopps trocknet, und meldet
  nach Sekunden `station_cleaning`, später `idle` und `not_charging`; dann holt
  `return_to_dock` ihn zurück. `continue-washing` wurde nach einem leeren Wassertank
  ausprobiert: Die Reinigung lief weiter. `clear-warning` folgt dem Originalcode und wurde noch nicht
  ausprobiert.
- `mop-washing` (alle drei Arten), die Befehle für die Station, der Verlauf und die Karte der
  neuesten Reinigung wurden am echten Roboter ausprobiert und mit der App verglichen. Einige
  Sekunden nach einem Befehl kann noch der alte Zustand gemeldet werden, und beim Leeren des
  Staubbehälters bleibt `state` bei `drying`. Der Verlauf dieses Roboters enthält keine Saugstufe.
  `reset` folgt dem Originalcode und wurde noch nicht ausprobiert. Die
  Karte einer acht Wochen alten Reinigung war noch abrufbar.
- Der getestete Roboter meldet keinen Wert für die Wischpads.
- Wie lange eine gespeicherte Anmeldung ohne Nutzung gültig bleibt, ist unbekannt.
- Die Karte des echten Roboters wurde mit der App verglichen, auch während einer Reinigung:
  Form, Räume, Positionen und Weg stimmen. Gedrehte Karten und andere Formate wurden nur mit
  dem Originalcode verglichen. Manchmal antwortet der Roboter ohne Karte; die Anfrage wird dann
  zweimal wiederholt. Teppiche, Sperrzonen, Möbel und Hindernisse werden nicht
  ausgewertet.
- Noch nicht enthalten: einzelne Räume reinigen, andere Einstellungen,
  Live-Updates.

## Probleme melden

Bitte lege ein [Issue](https://github.com/hkirn/python-dreame-client/issues) an und nenne die
Version der Bibliothek, Modell und Firmware des Roboters (erste Zeile von `dreame-status`, ohne
seinen Namen), die Region, den Befehl und die Fehlermeldung. Auch Rückmeldungen zu anderen
Modellen, die funktionieren, helfen.

**Veröffentliche keine** Passwörter, Tokens, `Device.id`, `raw` und auch keine Karte: Sie ist der
Grundriss deiner Wohnung.

## Entwicklung

```bash
git submodule update --init
.venv/bin/pip install -e ".[test]"
.venv/bin/python -m unittest discover -s tests
```

Die Tests brauchen weder Netzwerk noch Konto. Die Vergleiche mit dem Original werden
ohne das Submodul übersprungen.

| Pfad | Inhalt |
|---|---|
| `src/dreame_client/client.py` | `DreameCloud`: Sitzung, Anfragen, Befehle |
| `src/dreame_client/protocol.py` | Anfrageformat: Header, Signatur |
| `src/dreame_client/models.py` | Datenklassen, Umwandlung der Rohwerte |
| `src/dreame_client/codes.py` | Namen und IDs, **generiert** |
| `src/dreame_client/map.py` | Auswertung und Zeichnung der Karte |
| `src/dreame_client/cli.py` | `dreame-status`, `dreame-control`, `dreame-map`, `dreame-history` |
| `tools/sync_upstream.py` | übernimmt Änderungen des Originals |
| `third_party/dreame-vacuum` | Originalprojekt (Submodul), wird nie verändert |

### Änderungen des Originals übernehmen

```bash
git -C third_party/dreame-vacuum fetch --tags
git -C third_party/dreame-vacuum checkout <neuer Tag>
python3 tools/sync_upstream.py
.venv/bin/python -m unittest discover -s tests
```

- Wertenamen, IDs und Modelldaten werden aus dem Original generiert.
- Login, Header und Signatur sind von Hand geschrieben. Die Tests vergleichen ihr
  Ergebnis mit dem des Originalcodes.
- `sync_upstream.py` nennt nachgebaute Funktionen, die sich geändert haben. Diese von
  Hand vergleichen, danach das Skript mit `--reviewed` aufrufen.

Änderungen von Dreame selbst zeigen sich erst bei einer echten Anfrage.

## Entstehung

Den Code hat überwiegend Claude geschrieben, ein KI-Modell von Anthropic, auf Grundlage des
Originalprojekts. Der Entwickler hat ihn mit einem echten Roboter getestet.

## Lizenz und Dank

[MIT](LICENSE). Protokoll, IDs und Wertenamen stammen aus
[dreame-vacuum](https://github.com/Tasshack/dreame-vacuum) von Tasshack
([MIT](licenses/dreame-vacuum.LICENSE)). Danke für die Arbeit, die darin steckt!

„Dreame“ und „Dreamehome“ sind Namen ihrer jeweiligen Inhaber und werden nur
verwendet, um zu beschreiben, womit diese Bibliothek arbeitet.

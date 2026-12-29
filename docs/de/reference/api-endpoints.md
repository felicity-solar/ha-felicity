# API-Endpunkte

Diese Seite listet alle Cloud-Endpunkte, die die Integration verwendet oder
verwenden soll, was sie sendet, welche Felder sie liest — und in welchem
Umsetzungsstand sie sind. Sie ist die maßgebliche Quelle für den Stand; der Vertrag
selbst (bestätigte Antworten von Felicity, angenommene Payload-Formen) steht in
[`OPEN_API_CONTRACT.md`](../../OPEN_API_CONTRACT.md), offene Punkte in
[`OPEN_API_QUESTIONS.md`](../../OPEN_API_QUESTIONS.md). Englisch ist die
Quellseite; diese Übersetzung ist mit ihr synchron zu halten.

| Stand | Bedeutung |
| --- | --- |
| **verwendet** | Wird von der laufenden Integration heute aufgerufen: Die Datenaufrufe speisen Entities, Login und Refresh verwalten den Token. |
| **Parser + Tests** | Normalisierender Parser in `open_api.py`, mit Tests gegen angenommene Payloads abgesichert — die Formen folgen der Mapping-Specifikation vom 10.11.2026; die Echtbodys der verbundenen Endpunkte sind in `OPEN_API_CONTRACT.md` §1.4 gepinnt. Nicht im Coordinator verdrahtet. |
| **nicht begonnen** | Die Pfad-Konstante existiert, aber es gibt weder Parser noch Client-Methode, und nichts ruft sie auf. |
| **nicht umgesetzt** | Von Felicity genannt, aber es existiert weder Konstante noch Parser noch Aufruf. |

Alle Endpunkte liefern denselben Umschlag:

```json
{"code": 200, "message": "success", "data": {...}}
```

`code: 998` kommt mit HTTP 200 und bedeutet „nicht authentifiziert". Auf
`/openApi/**` markiert er, dass das Konto für diesen Endpunkt nicht
freigeschaltet ist: Der Aufruf degradiert für die Sitzung, statt eine
Reauth-Schleife auszulösen (der Ablauf wird über den Refresh-Pfad behandelt,
der `FelicityAuthError` → erneute Anmeldung wirft). Zahlen kommen als Strings,
„kein Wert" ist `null`, und Zeitstempel sind die Ortszeit der Anlage. Jeder
`/openApi/**`-Aufruf sendet `Authorization: Bearer_<token>`, `Lang: en_US` und
`X-User-Permission: HomeAssistant`.

Jeder Aufruf — auch der Login — sendet zusätzlich `Node: INT` oder `Node: EU`,
den Knoten des Eintrags. Der aktuelle FSolar-Webclient setzt ihn an derselben
Stelle (`rw = { INTERNATIONAL: "INT", EUROPE: "EU" }` im Bundle), und seit dem
Knoten-Rollout 2026-12 lehnt die Cloud ein bestehendes Konto von einem Client
ohne diesen Header ab:

```json
{"code": 1006062,
 "message": "Due to an upgrade of the Fsolar server, please update your app to the latest version.",
 "data": "..."}
```

Die Integration wirft dafür `FelicityClientUpgradeRequired` und zeigt den
Fehler `server_upgrade_required`, statt ein falsches Passwort zu behaupten
(`invalid_auth`) — die Zugangsdaten waren nie das Problem.

---

## Hosts

Felicity bedient die API über zwei Knoten. Der Config Flow fragt den Knoten vor
den Zugangsdaten ab und speichert ihn als `server`:

| Knoten (`server`) | Login / Refresh und `/openApi/**`-Datenaufrufe | Legacy-Host |
| --- | --- | --- |
| `international` (Standard) — `SERVER_INTERNATIONAL` | `open-api.felicitysolar.com` — `OPEN_API_BASE_URL` | `shine-api.felicitysolar.com` — `DEFAULT_API_BASE_URL` |
| `europe` — `SERVER_EUROPE` | `open-api-eu.felicitysolar.com` — `EU_OPEN_API_BASE_URL` | `shine-api-eu.felicitysolar.com` — `EU_API_BASE_URL` |

Der Knoten gilt pro Konto (dieselbe E-Mail kann je Knoten ein Konto haben) und
ist Teil der Unique ID des Eintrags. Bestehende Einträge ohne `server` behalten
die internationalen Hosts, weil `resolve_server()` darauf zurückfällt.

| Host | Verwendung |
| --- | --- |
| Open-API-Host — `open_api_base_url` | alle `/openApi/**`-Aufrufe: `POST /openApi/sec/login`, `POST /openApi/sec/refreshToken` sowie `/openApi/data/**`, `/openApi/devices/**` und `/openApi/plants/**` (im Entry als `open_api_data_base_url`) |
| Legacy-Host — `api_base_url` | eingestellte `/device/**`- und `/plant/**`-Endpunkte; nur noch für Abwärtskompatibilität |

Seit dem 24.12.2026 (Kundenentscheidung) laufen alle `/openApi/**`-Aufrufe für
International und Europe auf dem `open-api`-Host des Knotens. Seit dem
08.12.2026 ist das die einzige erlaubte API: Felicity hat die Legacy-Endpunkte
`/device/**` und `/plant/**` zurückgezogen („Home Assistant can only use the
API on this document").

---

## Heute in Verwendung

Login, Token-Refresh, `devicePowerData`, `deviceDataBasic`, `deviceSetting`,
`deviceDataWarn`, `deviceDataHistory` (Temperaturen, Laufzustand und
Meldezeitpunkt), `plants/list`, `devices/list`, `plantPowerData` und
`plantDataEnergy`. Alle diese Aufrufe, einschließlich Login und Token-Refresh,
laufen auf dem `open-api`-Host des Knotens.

### `POST /openApi/sec/login` — Login (`open-api`)

Body: `{"userName": "<E-Mail>", "password": "<RSA-verschlüsseltes Kontopasswort>"}`.
Das Passwort wird mit dem öffentlichen Schlüssel von Felicity verschlüsselt (RSA,
PKCS#1 v1.5) und nie gespeichert oder protokolliert. Liefert `token` (bereits mit
`Bearer_`-Präfix), `refreshToken`, `tokenExpireTime`, `refTokenExpireTime`.
Beide Ablaufwerte werden auf Sekunden normalisiert, beide Tokens im Config Entry
gespeichert.

Ein abgelehnter Login antwortet ebenfalls mit HTTP 200, aber mit einem
Business-Code und dem Grund in `message`/`data` (beobachtet am 11.11.2026,
bestätigt am 09.12.2026):

| Code | `message` | Bedeutung |
| --- | --- | --- |
| `10010027` | `RSA ciphertext error` | Passwort nicht entschlüsselbar — Schlüssel oder Padding geändert, nie ein falsches Passwort |
| `1002001` | `User does not exist` | unbekanntes Konto |
| `1002006` / `10020061` | `Wrong password` | falsches Passwort (letzte Ziffer variiert) |
| `2002006` | `password: must not be null` | Zugangsdaten fehlen |
| `1006062` | `Due to an upgrade of the Fsolar server …` | Client-Generation abgelehnt (`server_upgrade_required`) |

Die Zugangsdaten-Codes werden zu `invalid_auth` — sie beschreiben die
eingegebenen Daten, nicht eine kaputte API. Jeder andere Nicht-Erfolgs-Code
bleibt `api_error`, und jeder abgelehnte Login wird einmal mit Code und Meldung
protokolliert (nie mit Zugangsdaten).

### `POST /openApi/sec/refreshToken` — Token-Refresh (`open-api`)

Body: `{"refreshToken": "<Token>"}`. Liefert ein neues Paar; die alten Tokens
werden ersetzt und persistiert. Eine Neuanmeldung startet, wenn

- der HTTP-Status 401/403 ist, oder
- die Antwort keinen `data`-Block enthält, oder
- die Antwort kein neues `token` enthält.

HTTP 429, 5xx und Timeouts sind API- bzw. Verbindungsfehler: Die Sensoren werden
`unavailable`, der nächste Poll versucht es erneut. Eine Antwort mit `code: 998`
ist ein anderer Fall — HTTP 200 mit einem Auth-Code gilt als fehlgeschlagene
Anmeldung, wirft `FelicityAuthError` und startet die erneute Anmeldung.

### `GET /openApi/data/devicePowerData/{deviceSn}` — Leistungswerte

Die Live-Quelle für den gesamten Snapshot: `pvPower` (Solar), `emsPower`
(Batterie, positiv = laden), `gridPower` (Netz, + Bezug / − Einspeisung) und
`meterPower` (Hauslast). Kundenantwort vom 11.11.2026 (B2): Ist `gridPower` `0`
oder fehlt es, während `ctPower` einen Wert hat, ersetzt der CT-Wert ihn —
umgesetzt in `resolve_grid_power()`. Der aufgelöste Wert speist auch die
physischen Bezugs-/Einspeisekanäle der Energiezähler. `emsSoc` ist der
Ladezustand und wird so gemeldet, wie er kommt — eine `0` erscheint als `0 %`.

### `GET /openApi/data/deviceDataBasic/{deviceSn}` — Geräteinfo

Speist die diagnostischen Sensoren `collector_sn`, `device_status` und
`device_model`. Die Status-Codes sind am 11.11.2026 vom Kunden bestätigt:
`FT` Fault, `NM` Normal, `AL` Alarm, `OL` Offline, `NR` Inventory — alle fünf
sind in `_DEVICE_STATUS_ALIASES` abgebildet (die Langformen der Spec ebenso).

### `GET /openApi/cmd/deviceSetting/{deviceSn}` — Einstellungen lesen

Speist die diagnostischen Sensoren `operated_mode` (ENUM-Label aus
`OPERATED_MODE_LABELS`), die vier SoC-Grenzen und die beiden Stromgrenzen.
Der echte Read-Body ist ein flaches Objekt mit numerischen Werten. Nur die
GET-Richtung wird gelesen; geschrieben wird nichts.

**Ist das Konto für einen Endpunkt nicht freigeschaltet** — `/openApi/**`
antwortet mit HTTP 401/403 oder `code: 998` — ist dieser Aufruf für die Sitzung
nicht verfügbar: Die Live-Werte kommen weiter aus `devicePowerData`, die
Integration loggt eine Warnung pro Endpunkt, und die betroffenen
Diagnosesensoren bleiben `unknown`. Timeouts, 429 und 5xx lassen den Poll
weiterhin scheitern. Wird `devicePowerData` selbst abgelehnt, meldet der Poll
„keine Daten" statt eine Reauth-Schleife zu starten.

### `GET /openApi/data/deviceDataWarn/{deviceSn}` — Störungen und Alarme

Speist den `problem`-Binärsensor. Anfrage ohne `state`-Filter (der Endpunkt
liefert dann die Ereignisse des Standardfensters von sieben Tagen); optional
sind `startTime`/`endTime` (`yyyy-MM-dd HH:mm:ss`, gemeinsam, maximal sieben
Tage) und `state` (`0` unbearbeitet, `1` bearbeitet, `2` abgelaufen,
`3` in Bearbeitung). Gelesene Felder: `warringName` (lesbarer Text),
`warringType` (`F` Störung / `W` Alarm), `warnCode`, `dataTimeStr`, `timeZone`,
`deviceSn`. Eine Fehlercode-Tabelle ist nicht nötig.

Der Sensor meldet eine Störung, wenn im Antwortfenster ein `F`-Ereignis liegt —
die API hat **kein** Feld „aktuell aktiv“, und der `state`-Filter ist nicht
bestätigt (offen: `OPEN_API_QUESTIONS.md` §13). Deshalb wird bewusst nicht
gefiltert: ein verarbeiteter, aber weiter aktiver Fehler darf nicht
verschwinden. Die Zeitpunkte stehen im Attribut `faults`. Wird der Endpunkt
abgelehnt (401/403/998), bleibt der Sensor `unknown`.

### `GET /openApi/data/deviceDataHistory/{deviceSn}` — Temperaturen

Speist die vier diagnostischen Temperatursensoren. Anfrage: `dateStr` (lokale
Zeit), `pageNum=1`, `pageSize=1`; der Endpunkt sortiert neueste zuerst (live am
16.11.2026 verifiziert, vom Kunden bestätigt), der eine Datensatz ist also der
`dateStr` ist die **lokale** Zeit der Anlage (Kunde, 2026-11-20), entnommen aus
`devices/list.timeZone` (z. B. `UTC+08:00`) und einmal beim Setup gelesen.
Auch die Zeitstempel der Datensätze sind anlagenlokal und werden mit dieser
Zone versehen.

300 Datensätze brauchten ~9 s, ein Datensatz ~0,2 s. Gelesene Felder:
`tempMax`/`tempMin` (Kühlkörper/Umgebung des Wechselrichters, bestätigt am
2026-11-19), alle °C. `devTempMax`/`devTempMin` liefert der T-REX nicht.
Die Leistungswerte der Historie sind modellabhängig (T-REX kW, IVGM W) und
bleiben ungenutzt; eine `200`-Antwort ohne Datensatzliste lässt die Sensoren
`unknown`.

### Laufzustand und Meldezeitpunkt

Beide kommen aus `deviceDataHistory` — der Hersteller hat am 09.12.2026
bestätigt, dass `dataList.workMode` der Live-Laufzustand und
`dataList.deviceDataTime` der gerätelokale Zeitpunkt der Meldung ist. `workMode`
ist ein numerisches Enum (T-REX 0-8, IVGM 0-6, gemeinsame Bedeutung), das
`open_api.WORK_MODE_LABELS` in ein Label übersetzt; ein unbekannter Code bleibt
`unknown`, statt ein erfundenes Label zu bekommen.

---

## Open API — teilweise verbunden

Die drei Hybrid-Endpunkte des Abschnitts oben (`devicePowerData`,
`deviceDataBasic`, `deviceSetting`) speisen seit 11.11.2026 Entities; alles
übrige in diesem Abschnitt nicht. Die von Felicity genannten
Störmeldungs-Endpunkte stehen am Ende, damit die Lücke sichtbar bleibt.

### Parser + Tests

| Endpunkt | Anfrage | Primäre Felder |
| --- | --- | --- |
| `GET /openApi/plants/list` | keine Parameter | `plantId`, `plantName`, `status`, `capacity` (kWp), Betreiber, Installationsdatum, PV-Leistung |
| `GET /openApi/data/plantPowerData/{plantId}` | – | `pvPower`, `gridPower`, `batteryPower`, `batterySoc`, `loadPower`, `dataTime` — Aggregat der Anlage |
| `GET /openApi/data/plantDataEnergy` | `plantId`, `timeDimension` (`day`/`month`), `dateStr` (`<yyyy-mm-dd> 00:00:00`) | PV heute/Monat/Jahr/Gesamt, Netzbezug/-einspeisung heute, Batterie laden/entladen heute — pro Periode |
| `GET /openApi/devices/list` | `plantId` | `deviceSn`, `deviceModel`, `typeCode`, `subTypeCode`, `moduleVersion`, `online`, `ratedPower` in kWp, `deviceRole` (0 stand-alone, 1 Slave, 2 Master) |

Die drei verbundenen Endpunkte stehen unter „Heute in Verwendung" oben; ihre
Parser-Zeilen gehören dorthin.

Die Alias- und Rückfallketten hinter diesen Namen stehen in
`OPEN_API_CONTRACT.md` §1.3 und in `open_api.py`; der Hausverbrauch als *Energie*
gehört noch nicht zu den geparsten Feldern (die Live-Leistungen `loadPower` aus
`plantPowerData` und `meterPower` aus `devicePowerData` schon).

Die Feldnamen und Bereiche stammen aus der Data Point & Cloud API Mapping
Specification vom 10.11.2026 und sind für die drei verbundenen Endpunkte durch
die realen Sample-Bodies vom 11.11.2026 bestätigt (`OPEN_API_CONTRACT.md` §1.4).
Die zweite Kundenrunde vom 11.11.2026 hat die `plantDataEnergy`-Parameter
geklärt: Der Periodenparameter ist `type`, `total` ist erlaubt und die Werte
sind **Deltas pro Periode**, keine kumulativen Zähler
(`OPEN_API_CONTRACT.md` §1.5).

### Energiezähler

`GET /openApi/data/plantDataEnergy` (anlagenweit, `plantId`, `timeDimension=day`,
`dateStr=<yyyy-mm-dd> 00:00:00`) speist die sechs Energiesensoren: `generateEnergy`,
`gridInput`, `feedOutput`, `batCharEnergy`+`bat2ChartEnergy`,
`batDisEnergy`+`batDis2Energy` und `gridTiedEnergy` werden zu Solar, Netz
Bezug/Einspeisung, Batterie laden/entladen und Hausverbrauch. Ist der
Anlagensatz leer, gilt `GET /openApi/data/deviceDataEnergy` (gleiche Form, für
den ausgewählten Wechselrichter), danach die lokale Leistungsintegration.

`GET /openApi/cmd/deviceSetting/params` und `POST /openApi/cmd/deviceSetting`
werden vom opt-in-Schreibpfad genutzt (`enable_controls`, Standard aus,
`DESIGN.md` §7.5). `params` liefert die modellabhängigen Bereiche und die
`operatedMode`-Labels; der Write sendet nur das geänderte Feld mit `deviceSn`
im Body.

### Nichts Unbenanntes mehr

Jeder von Felicity genannte Endpunkt ist entweder im Einsatz oder durch einen
Parser abgedeckt; die Schreibrichtung von `deviceSetting` ist opt-in.

---

## Rate-Limits und Polling

- 300 Requests pro Minute und Konto.
- Ein Poll kostet fünf Requests: `devicePowerData`, `deviceDataBasic`,
  `deviceSetting`, `deviceDataWarn` und `deviceDataHistory`.
- Mit aktivierter Steuerung kommen höchstens zwei Writes pro Minute und Gerät
  hinzu, jeweils mit einem zusätzlichen Leseaufruf davor.
- Die Zeitzone der Anlage wird einmalig aus `devices/list` gelesen und gecacht.
- Die Anlagensummen pollen jeden Wechselrichter alle 300 s.
- Der Token wird 60 s vor Ablauf proaktiv erneuert, der Refresh ist also ein
  seltener Zusatz-Request und kein Kostenfaktor pro Poll.

Die Zahlen stammen aus `const.py` (`PLANT_TOTALS_INTERVAL = 300`,
`DEFAULT_SCAN_INTERVAL = 60`); die 300 Requests pro Minute stehen im bestätigten
Vertrag. Beim Standardintervall von 60 s sind das rund fünf Requests pro Minute
plus der Anlagensummen-Poll alle fünf Minuten — deutlich unter dem Limit.

---

## Regeln der Parser

1. Ein fehlendes Feld bleibt `None` und wird `unknown`, niemals `0`.
2. Strings mit Einheit (`"3.2 kW"`) werden abgelehnt, solange die Einheiten
   unbestätigt sind — eine falsche Einheit ist schlimmer als kein Wert.
3. Vorzeichen werden an einer Stelle normalisiert: Batterie positiv = laden,
   Netz positiv = Bezug (für die Anzeige konfigurierbar).
4. Ein fehlgeschlagener Poll macht **alle** Sensoren `unavailable`; es gibt
   keinen alten Wert als Rückfall.

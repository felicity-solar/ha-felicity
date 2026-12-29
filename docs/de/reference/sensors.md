# Sensoren – Referenz

## Leistungssensoren

| Key | Name | Einheit | Device Class | State Class |
|---|---|---|---|---|
| `solar_generation_power` | Solarerzeugungsleistung | `W` | `power` | `measurement` |
| `battery_power` | Batterielade-/Entladeleistung | `W` | `power` | `measurement` |
| `battery_soc` | Batterieladezustand | `%` | `battery` | `measurement` |
| `grid_power` | Netzbezug/-einspeisung | `W` | `power` | `measurement` |
| `home_power` | Hauslast | `W` | `power` | `measurement` |

**Vorzeichen:**
- Batteriepower: positiv = laden, negativ = entladen
- Netzpower: positiv = Bezug (Standard), negativ = Einspeisung — umkehrbar über Optionen

**Cloud-Quelle:** `solar_generation_power`, `battery_power`, `grid_power` und
die Hauslast kommen aus `devicePowerData` als Hauptquelle mit Legacy-Rückfall;
`grid_power` nutzt den vom Kunden bestätigten `ctPower`-Ersatz, wenn `gridPower`
`0` oder leer ist, und eine harte Open-API-`0` überschreibt nie einen gemessenen
Legacy-Wert. Der aufgelöste Netzwert speist auch die Bezugs-/Einspeisekanäle der
Energiesensoren. `battery_soc` ist `devicePowerData.emsSoc` (Aliase `soc`,
`batterySoc`, `battSoc`, `btSOC`, `btSOC2`; siehe `api-endpoints.md`).

**TCP-Quelle (IVGM8K):** `grid_power` ist die Summe aus `0x1173`/`0x1174`/
`0x1175`, die Hauslast die Summe aus `0x1120`/`0x1121`/`0x1122` und
`battery_soc` kommt aus `0x1138` mit `0x113B` als Rückfall, wenn die erste
Batterie fehlt. Fehlende Register bleiben `unknown` statt `0`.

## Energiesensoren

| Key | Name | Einheit | Device Class | State Class |
|---|---|---|---|---|
| `solar_energy` | Solarenergie (heute) | `kWh` | `energy` | `total` + `last_reset` |
| `grid_import_energy` | Netzbezug Energie (heute) | `kWh` | `energy` | `total` + `last_reset` |
| `grid_export_energy` | Netzeinspeisung Energie (heute) | `kWh` | `energy` | `total` + `last_reset` |
| `battery_charge_energy` | Batterieladung Energie (heute) | `kWh` | `energy` | `total` + `last_reset` |
| `battery_discharge_energy` | Batterieentladung Energie (heute) | `kWh` | `energy` | `total` + `last_reset` |
| `home_energy` | Hausverbrauch (heute) | `kWh` | `energy` | `total` + `last_reset` |
| `solar_month_energy` | Solarenergie (Monat) | `kWh` | `energy` | `total` + `last_reset` |
| `grid_import_month_energy` | Netzbezug Energie (Monat) | `kWh` | `energy` | `total` + `last_reset` |
| `grid_export_month_energy` | Netzeinspeisung Energie (Monat) | `kWh` | `energy` | `total` + `last_reset` |
| `battery_charge_month_energy` | Batterieladung Energie (Monat) | `kWh` | `energy` | `total` + `last_reset` |
| `battery_discharge_month_energy` | Batterieentladung Energie (Monat) | `kWh` | `energy` | `total` + `last_reset` |
| `home_month_energy` | Hausverbrauch (Monat) | `kWh` | `energy` | `total` + `last_reset` |

Die Energiesensoren folgen dem Tageswert der **Anlage** (`plantDataEnergy`,
Summe aller Wechselrichter), wenn das Konto Open-API-Zugang hat; fehlt dieser
Datensatz, gilt der Tageswert des ausgewählten Wechselrichters
(`deviceDataEnergy`), und ohne beides werden die Werte lokal aus den
Leistungswerten integriert. Eine Anlage mit 12 Wechselrichtern meldet 87,5 kWh
PV im Anlagensatz, wo der Master allein 46,1 kWh hat (geprüft am 14.12.2026).

Lokales TCP (IVGM8K) liest eigene Tages- und Monatsregister, sodass Cloud und
TCP dieselben zwölf Zähler mit `last_reset` um lokale Mitternacht (Tag) bzw.
am Monatsanfang (Monat) bereitstellen. Ältere Firmware, die die Tages-/Monats-
register ablehnt, liefert noch die Lebensdauerzähler (`0x1195`–`0x11B0`);
daraus werden Tages- und Monatsdeltas mit gespeicherten Baselines abgeleitet.
Der Cloud-Monatszähler summiert die gemessenen Tageswerte des aktuellen Monats.
Damit bleiben die Tages-/Monatswerte der HA-Statistik auch bei verpasster
00:00-Abfrage oder mehrtägiger Verbindungslücke korrekt. Die Tages- und
Monatsdiagramme im automatischen Dashboard zeigen den Zählerstand am Ende jedes
Tages bzw. Monats (`state`-Statistik) und für den aktuellen Tag/Monat den
Live-Zustand der Entität. Ohne native Zähler
wechseln alle zwölf Entitäten auf `total_increasing` ohne `last_reset`.

## Anlagen-Sensoren (Summe aller Wechselrichter)

Diese fünf Sensoren hängen an einem eigenen Gerät (`<Anlage> (plant)`) und sind
die Summe über alle Wechselrichter der Anlage – sie erscheinen nicht auf der
Geräteseite des Wechselrichters. Quelle: `devicePowerData` jedes
Wechselrichters, Aktualisierung alle fünf Minuten; ein einzelnes fehlerhaftes
Gerät wird übersprungen.

| Key | Name | Einheit | Quelle |
|---|---|---|---|
| `plant_solar_power` | Anlage Solarleistung | `W` | Summe `pvPower` |
| `plant_grid_power` | Anlage Netzleistung | `W` | `gridPower` des Masters (eine Netzverbindung) |
| `plant_battery_power` | Anlage Batterieleistung | `W` | Summe `emsPower` |
| `plant_home_power` | Anlage Hauslast | `W` | `meterPower` des Masters (Netzmesser) |
| `plant_battery_soc` | Anlage Batterieladestand | `%` | `emsSoc` des Masters |

## Diagnose-Sensoren (Open API)

Nur lesende Sensoren, gespeist von der Open API (`deviceDataBasic` /
`deviceSetting`), alle mit `entity_category: diagnostic`:

| Key | Name | Einheit | Device Class | Quelle |
|---|---|---|---|---|
| `collector_sn` | Collector-Seriennummer | – | – | `deviceDataBasic.collectorSn`; Modbus TCP `0x5104`–`0x5113` (zwei ASCII-Ziffern pro Wort, NUL-gefüllt) |
| `device_status` | Gerätestatus | - | - | `deviceDataBasic.status` (`FT` Fault, `NM` Normal, `AL` Alarm, `OL` Offline, `NR` Inventory) |
| `work_mode` | Arbeitsmodus | – | – | `deviceDataHistory.workMode` über `WORK_MODE_LABELS`; Modbus TCP `0x1100`; als eigener Sensor aufgezeichnet, damit die Geräteinformation einen echten Verlauf hat |
| `device_model` | Gerätemodell | – | – | `deviceDataBasic.deviceModel` |
| `operated_mode` | Betriebsmodus (Einstellung) | – | `enum` | `deviceSetting.operatedMode`; Modbus TCP `0x2144` |
| `grid_auto_start_charge_soc` | Netz-Ladestart-SOC | `%` | – | `deviceSetting.gridAutoStartChargeSoc`; Modbus TCP `0x2120` |
| `grid_auto_exit_charge_soc` | Netz-Ladeende-SOC | `%` | – | `deviceSetting.gridAutoExitChargeSoc`; Modbus TCP `0x2121` |
| `gen_auto_start_charge_soc` | Generator-Ladestart-SOC | `%` | – | `deviceSetting.genAutoStartChargeSoc`; Modbus TCP `0x2122` |
| `gen_auto_exit_charge_soc` | Generator-Ladeende-SOC | `%` | – | `deviceSetting.genAutoExitChargeSoc`; Modbus TCP `0x2123` |
| `battery_max_charged_current` | Max. Batterieladestrom | `A` | `current` | `deviceSetting.batteryMaxChargedCurrent`; Modbus TCP `0x2117` (0,1 A) |
| `battery_max_discharge_current` | Max. Batterieentladestrom | `A` | `current` | `deviceSetting.batteryMaxDischargeCurrent`; Modbus TCP `0x2118` (0,1 A) |
| `heat_sink_temp` | Kühlkörpertemperatur | `°C` | `temperature` | `deviceDataHistory.tempMax`; Modbus TCP `max(0x1144, 0x1145)` (×1) |
| `ambient_temp` | Umgebungstemperatur | `°C` | `temperature` | `deviceDataHistory.tempMin`; Modbus TCP `0x1146` (×1) |
| `firmware_version` | Firmware-Version | – | – | `deviceDataBasic.firmwareVersion` |
| `rated_power` | Nennleistung | `kWp` | – | `deviceDataBasic.ratedPower` |

Die beiden Temperatursensoren sind die **Kühlkörper**- (`tempMax`) und
**Umgebungs**temperatur (`tempMin`) des Wechselrichters, vom Kunden am
2026-11-19 bestätigt. `devTempMax`/`devTempMin` sind im T-REX-Payload nicht
enthalten und werden nicht gelesen; die falsch benannten
`inverter_temp_*`/`battery_temp_*`-Entities des 0.13.x-Entwurfs entfernt die
Config-Entry-Migration 5.

Ein fehlender Wert ist `unknown`, nie `0`. Unbekannte `operatedMode`-Codes
außerhalb des Spec-Enums werden unverändert angezeigt und dynamisch an die
ENUM-Optionen angehängt — ein faktisch unbekannter Code darf die Entity nicht
zum Absturz bringen.

## Diagnose-Attribute

Alle Sensoren tragen folgende Zusatzattribute:

| Attribut | Beschreibung |
|---|---|
| `last_reported` | Cloud: Zeitstempel des neuesten `deviceDataHistory`-Eintrags (`deviceDataTime`, Gerätezeit). Modbus TCP: Zeitpunkt des letzten erfolgreichen Register-Reads, wenn das Profil keinen Gerätezeitstempel liefert |
| `work_mode` | Laufmodus des Wechselrichters aus `deviceDataHistory.dataList.workMode` (`operated_mode` ist nur die konfigurierte Strategie) |
| `device_sn` | Seriennummer des erkannten Geräts |
| `source` | `demo`, `open_api` oder `modbus` |
| `last_fault` | Jüngste Störung aus `deviceDataWarn` als "<Code> · <Name>", z. B. `45 · 逆变电压故障`. Attribute: `fault_code`, `fault_name`, `fault_type` (`F`/`W`), `fault_time`, `fault_count`. Der **State** ändert sich je Störung, deshalb stehen Code und Bedeutung im Recorder-Verlauf und im Logbuch. |

`work_mode` steht zusätzlich als eigener Sensor oben zur Verfügung; genau diesen
öffnet die Geräteinformation im Dashboard als Verlauf. `last_reported`, `source`
und `device_sn` sind dort nur Anzeige: ihre Zeilen haben keine Tap-Action und
können daher nicht mehr den Netzleistungs-Graphen einer gemeinsamen Entität
öffnen.

Zusätzlich trägt der Batterie-SoC-Sensor den rohen Spec-Wert aus
`devicePowerData` neben seinem Legacy-Zustand, und der Netz-Sensor spiegelt den
aufgelösten Open-API-Wert:

| Attribut | Auf Sensor | Beschreibung |
|---|---|---|
| `open_grid_power_w` | `grid_power` | Aufgelöster Open-API-Netzwert: `devicePowerData.gridPower`, wobei `ctPower` einen `0`-/fehlenden Grid-Port-Wert ersetzt (Kundenantwort 11.11.2026). Er trägt immer das Spec-Vorzeichen (`positive = import`), weicht also bei aktivierter Option `positive = export` vom angezeigten Zustand ab — und im Legacy-Fallback, wenn die Open API nichts oder eine harte `0` liefert, die das Legacy-Payload füllt (der `acTtlInPower`-Fall) |
| `open_battery_soc` | `battery_soc` | Rohes `devicePowerData.emsSoc` — der Zustand bleibt mit dem `emsSoc == 0 → battSoc`-Rückfall legacy-gefüttert, weil `0`/leer „keine Batteriekommunikation" bedeutet |

## Störungs- und Alarm-Sensoren (Text)

| Key | Name | Zustand |
|---|---|---|
| `problem` | Störung | Störungscode oder `-` |
| `alarm` | Alarm | Alarmcode oder `-` |

Cloud: der Störungscode stammt aus `/openApi/data/deviceDataWarn/{deviceSn}`
(`warringType: F`), der Alarmcode aus `W`-Ereignissen. Beide Sensoren bleiben
`unknown`, solange der Ereignis-Endpunkt nicht lesbar ist — ein Konto ohne
Open-API-Zugang wirkt nie störungsfrei.

Modbus TCP: Störungen stammen aus dem niedrigsten gesetzten Bit in `0x1112`–
`0x1117` (Bitposition + 1, zweistellig); Alarme aus `0x110B`–`0x1110` nach
derselben Regel. Störung und Alarm sind unabhängig: Beide können gleichzeitig
aktiv sein und erscheinen auf je eigenem Sensor; `-` bedeutet, dass kein
passender Code aktiv ist. `0x1111` wird nicht ausgewertet.

## Steuerungs-Entities (optional)

Werden standardmäßig angelegt; nur `enable_controls: false` entfernt sie. Sie sind
`config`-Entities und zeigen nie einen angenommenen Wert — nach einem Write
liest der Coordinator nach 30 s erneut.

| Plattform | Key | Name | Einheit | Bereich (Fallback) |
|---|---|---|---|---|
| `select` | `operated_mode` | Betriebsmodus | – | 0/1/2/4 |
| `number` | `grid_auto_start_charge_soc` | Netzladung Start-SoC | `%` | 0–100 |
| `number` | `grid_auto_exit_charge_soc` | Netzladung Stopp-SoC | `%` | 5–100 |
| `number` | `gen_auto_start_charge_soc` | Generator Start-SoC | `%` | 0–100 |
| `number` | `gen_auto_exit_charge_soc` | Generator Stopp-SoC | `%` | 5–100 |
| `number` | `battery_max_charged_current` | Maximaler Ladestrom | `A` | 0–55 |
| `number` | `battery_max_discharge_current` | Maximaler Entladestrom | `A` | 0–55 |

Die Bereiche sind Fallbacks; `deviceSetting/params` hat Vorrang. Vor jedem
Write wird der aktuelle Wert gelesen: Ist er schon gesetzt, entfällt der POST
und es wird kein Kontingent verbraucht. Nur Master und Stand-alone nehmen
Writes an, höchstens zweimal pro Minute. Die Labels des `select` kommen
vom Gerät (`deviceSetting/params`), das bestätigte Familienprofil ist der
Fallback. Ohne beides erscheint das Repair-Issue `unknown_device_family`
(`DESIGN.md` §7.5).

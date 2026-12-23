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

**Quelle (hybrid seit 11.11.2026):** `solar_generation_power`, `battery_power`
und `grid_power` kommen aus `devicePowerData` als Hauptquelle mit
Legacy-Rückfall; `grid_power` nutzt den vom Kunden bestätigten `ctPower`-Ersatz,
wenn `gridPower` `0` oder leer ist, und eine harte Open-API-`0` überschreibt nie
einen gemessenen Legacy-Wert. Der aufgelöste Netzwert speist auch die
Bezugs-/Einspeisekanäle der Energiesensoren. `battery_soc` bleibt
legacy-gefüttert: Ein `0`/leeres `emsSoc` bedeutet, dass der Wechselrichter
keine Kommunikation mit dem Batteriepaket hat (Kundenantwort 11.11.2026),
deshalb bleibt die `battSoc`-Präferenz erhalten (siehe `api-endpoints.md`).

## Energiesensoren

| Key | Name | Einheit | Device Class | State Class |
|---|---|---|---|---|
| `solar_energy` | Solarenergie | `kWh` | `energy` | `total_increasing` |
| `grid_import_energy` | Netzbezug Energie | `kWh` | `energy` | `total_increasing` |
| `grid_export_energy` | Netzeinspeisung Energie | `kWh` | `energy` | `total_increasing` |
| `battery_charge_energy` | Batterieladung Energie | `kWh` | `energy` | `total_increasing` |
| `battery_discharge_energy` | Batterieentladung Energie | `kWh` | `energy` | `total_increasing` |
| `home_energy` | Hausverbrauch (kumuliert) | `kWh` | `energy` | `total_increasing` |

Die Energiesensoren folgen dem Tageswert der **Anlage** (`plantDataEnergy`,
Summe aller Wechselrichter), wenn das Konto Open-API-Zugang hat; fehlt dieser
Datensatz, gilt der Tageswert des ausgewählten Wechselrichters
(`deviceDataEnergy`), und ohne beides werden die Werte lokal aus den
Leistungswerten integriert. Eine Anlage mit 12 Wechselrichtern meldet 87,5 kWh
PV im Anlagensatz, wo der Master allein 46,1 kWh hat (geprüft am 14.12.2026).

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
| `collector_sn` | Collector-Seriennummer | – | – | `deviceDataBasic.collectorSn` |
| `device_status` | Gerätestatus | - | - | `deviceDataBasic.status` (`FT` Fault, `NM` Normal, `AL` Alarm, `OL` Offline, `NR` Inventory) |
| `device_model` | Gerätemodell | – | – | `deviceDataBasic.deviceModel` |
| `operated_mode` | Betriebsmodus (Einstellung) | – | `enum` | `deviceSetting.operatedMode`, Label aus `OPERATED_MODE_LABELS` |
| `grid_auto_start_charge_soc` | Netz-Ladestart-SOC | `%` | – | `deviceSetting.gridAutoStartChargeSoc` |
| `grid_auto_exit_charge_soc` | Netz-Ladeende-SOC | `%` | – | `deviceSetting.gridAutoExitChargeSoc` |
| `gen_auto_start_charge_soc` | Generator-Ladestart-SOC | `%` | – | `deviceSetting.genAutoStartChargeSoc` |
| `gen_auto_exit_charge_soc` | Generator-Ladeende-SOC | `%` | – | `deviceSetting.genAutoExitChargeSoc` |
| `battery_max_charged_current` | Max. Batterieladestrom | `A` | `current` | `deviceSetting.batteryMaxChargedCurrent` |
| `battery_max_discharge_current` | Max. Batterieentladestrom | `A` | `current` | `deviceSetting.batteryMaxDischargeCurrent` |
| `heat_sink_temp` | Kühlkörpertemperatur | `°C` | `temperature` | `deviceDataHistory.tempMax` |
| `ambient_temp` | Umgebungstemperatur | `°C` | `temperature` | `deviceDataHistory.tempMin` |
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
| `last_reported` | Meldezeit des neuesten `deviceDataHistory`-Satzes (`deviceDataTime`, Gerätezeit) |
| `work_mode` | Laufmodus des Wechselrichters aus `deviceDataHistory.dataList.workMode` (`operated_mode` ist nur die konfigurierte Strategie) |
| `device_sn` | Seriennummer des erkannten Geräts |
| `source` | `demo` oder `open_api` |
| `last_fault` | Jüngste Störung aus `deviceDataWarn` als `"<Code> · <Name>"`, z. B. `45 · 逆变电压故障`. Attribute: `fault_code`, `fault_name`, `fault_type` (`F`/`W`), `fault_time`, `fault_count`. Der **State** ändert sich je Störung, deshalb stehen Code und Bedeutung im Recorder-Verlauf und im Logbuch — der `problem`-Binärsensor bleibt der schnelle Ja/Nein-Indikator. |

Zusätzlich trägt der Batterie-SoC-Sensor den rohen Spec-Wert aus
`devicePowerData` neben seinem Legacy-Zustand, und der Netz-Sensor spiegelt den
aufgelösten Open-API-Wert:

| Attribut | Auf Sensor | Beschreibung |
|---|---|---|
| `open_grid_power_w` | `grid_power` | Aufgelöster Open-API-Netzwert: `devicePowerData.gridPower`, wobei `ctPower` einen `0`-/fehlenden Grid-Port-Wert ersetzt (Kundenantwort 11.11.2026). Er trägt immer das Spec-Vorzeichen (`positive = import`), weicht also bei aktivierter Option `positive = export` vom angezeigten Zustand ab — und im Legacy-Fallback, wenn die Open API nichts oder eine harte `0` liefert, die das Legacy-Payload füllt (der `acTtlInPower`-Fall) |
| `open_battery_soc` | `battery_soc` | Rohes `devicePowerData.emsSoc` — der Zustand bleibt mit dem `emsSoc == 0 → battSoc`-Rückfall legacy-gefüttert, weil `0`/leer „keine Batteriekommunikation" bedeutet |

## Binäre Sensoren

| Key | Name | Device class |
|---|---|---|
| `problem` | Problem | `problem` |

Störungen aus `/openApi/data/deviceDataWarn/{deviceSn}` (`warringType: F`) im
Antwortfenster des Endpunkts (Standard: sieben Tage). `W` (Alarm) allein schaltet
nicht ein. Der Zustand bleibt `unknown`, solange der Ereignis-Endpunkt nicht
lesbar ist — ein Konto ohne Open-API-Zugang wirkt nie störungsfrei. Attribute:
`faults` (Name, Code, Typ, Zeitpunkt), `fault_count`.

## Steuerungs-Entities (optional)

Entstehen nur mit der Option `enable_controls` (Standard aus). Sie sind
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

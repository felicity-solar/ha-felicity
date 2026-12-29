# Felicity Energy für Home Assistant

Custom Integration für **Felicity Solar** Hybrid-Wechselrichter und Batterien.
Sie liest die Live-Werte über die Felicity Cloud und stellt elf Haupt-,
sechzehn diagnostische Sensoren und einen Störungssensor bereit.

Der aktuelle Stand läuft hybrid: Die Open API von Felicity (`/openApi/**`) auf
`open-api.felicitysolar.com` (International) bzw.
`open-api-eu.felicitysolar.com` (Europe) speist die abgedeckten Leistungswerte
(inklusive Netzleistung mit `ctPower`-Ersatz), die diagnostischen Sensoren sowie
`work_mode` und `last_reported` (der Live-Endpunkt `devicePowerData` liefert
weder Laufzustand noch Geräte-Zeitstempel) und den SoC-Rückfall (`0`/leeres
`emsSoc` heißt „keine Batteriekommunikation") — siehe
[API-Endpunkte](reference/api-endpoints.md).

**Repository:** <https://github.com/felicity-solar/ha-felicity>

---

## Sensoren

| Sensor | Einheit | Device Class | State Class |
| --- | --- | --- | --- |
| Solarerzeugungsleistung | `W` | `power` | `measurement` |
| Batterieladezustand | `%` | `battery` | `measurement` |
| Batterielade-/Entladeleistung | `W` | `power` | `measurement` |
| Netzbezug/-einspeisung | `W` | `power` | `measurement` |
| Hauslast | `W` | `power` | `measurement` |
| Solarenergie | `kWh` | `energy` | `total_increasing` |
| Netzbezug Energie | `kWh` | `energy` | `total_increasing` |
| Netzeinspeisung Energie | `kWh` | `energy` | `total_increasing` |
| Batterieladung Energie | `kWh` | `energy` | `total_increasing` |
| Batterieentladung Energie | `kWh` | `energy` | `total_increasing` |
| Hausverbrauch (kumuliert) | `kWh` | `energy` | `total_increasing` |

Die sechs Energiesensoren werden aus den Leistungswerten integriert und
persistent gespeichert. Sie sind direkt im Energie-Dashboard nutzbar.
Der Hausverbrauch ist die Bilanz `PV + Netz − Batterie`.

---

## Funktionsumfang

- **Abfrage** über den HA-`DataUpdateCoordinator` (Standard 60 s, einstellbar 30–900 s).
- **Zwei Anmeldewege** – ohne Speicherung eines Kontopassworts:
  - **Demo** – deterministische Simulation, keine Zugangsdaten nötig.
  - **Konto** – Anmeldung mit E-Mail-Adresse und Passwort des Felicity-Cloud-Kontos.
    Die Anmeldung läuft über TLS; der zweite Login-Schritt verschlüsselt das
    daraus abgeleitete Secret zusätzlich mit RSA. Gespeichert werden
    ausschließlich Access- und Refresh-Token, nie das Passwort.
- **Automatisches Dashboard** – nach dem Einrichten wird ein Lovelace-Dashboard in der Sidebar erstellt (eines pro Konto, standardmäßig aktiv, in den Optionen abschaltbar); mit aktivierter Steuerung kommt eine vierte Ansicht dazu.
- **Steuerung (standardmäßig aktiv)** – Betriebsmodus (select) und sechs schreibbare Grenzen (Netz-/Generator-SoC, max. Lade-/Entladestrom) für Cloud- und lokale TCP-Geräte. Werte im Dashboard-Formular ändern und **Speichern** drücken; nur geänderte Felder gehen raus. Nur Master/Stand-alone, höchstens zwei Writes pro Minute, erst lesen, dann schreiben, Read-back nach 30 s.
- **Schneller Temperatur-Verlauf** – es wird nur der jüngste `deviceDataHistory`-Datensatz geladen (`pageSize=1`); die Temperaturen antworten in unter einer Sekunde statt einen ganzen Tag zu laden.
- **Keine erfundenen Nullwerte.** Fehlt ein Messwert, wird der Sensor `unknown`. Schlägt der Abruf fehl, werden **alle** Sensoren `unavailable` – niemals `0 W` oder `0 %`.
- **Erneute Anmeldung**, wenn der Token nicht mehr erneuerbar ist; zusätzlich **Neu konfigurieren** im Drei-Punkte-Menü, um jederzeit neu anzumelden.
- **Mehrere Konten:** Mehrere Config Entries können gleichzeitig laufen, jeder mit eigenem Sensor-Set und eigenem Dashboard.

---

## Installation

### HACS (empfohlen)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=felicity-solar&repository=ha-felicity&category=integration)

1. `https://github.com/felicity-solar/ha-felicity` in HACS als benutzerdefiniertes
   Repository (Kategorie **Integration**) hinzufügen.
2. **Felicity Energy** installieren und Home Assistant neu starten.
3. **Einstellungen → Geräte & Dienste → Integration hinzufügen → „Felicity Energy“**.

### Manuell

1. Release-ZIP `felicity_energy.zip` von
   [Releases](https://github.com/felicity-solar/ha-felicity/releases) herunterladen.
2. Den Ordner `<HA-Konfiguration>/custom_components/felicity_energy/` anlegen
   und den Inhalt des ZIPs hinein entpacken, so dass dieser Pfad entsteht:

   ```
   <HA-Konfiguration>/custom_components/felicity_energy/manifest.json
   ```

3. Home Assistant neu starten.
4. **Einstellungen → Geräte & Dienste → Integration hinzufügen → „Felicity Energy“**.

### Entwicklung aus dem Repository

```bash
git clone https://github.com/felicity-solar/ha-felicity.git
```

Ordner `custom_components/felicity_energy` in die HA-Konfiguration kopieren und
Home Assistant neu starten.

---

## Einrichtung

### Demo-Modus

1. Integration hinzufügen → **„Demo-Modus (simulierte Werte, keine
   Zugangsdaten)“** wählen → Bestätigen.

Alle Sensoren mit simulierten Werten entstehen sofort. Demo schaltet sich
**nie** automatisch ein, wenn die Cloud-Verbindung fehlschlägt.

### Felicity-Cloud-Konto (produktiv)

1. Integration hinzufügen → **ein Dialog sammelt alles**:
   - **Server**: den Cloud-Knoten wählen, auf dem das Konto registriert ist —
     **International** (Standard) oder **Europe**. Maßgeblich ist das Konto,
     nicht der Standort der Home-Assistant-Instanz: Konten aus dem europäischen
     Portal liegen auf dem Europe-Knoten.
   - **Anmeldeverfahren**: Anmeldung mit E-Mail und Passwort.
   - **E-Mail-Adresse** und **Passwort** (`https://shine.felicitysolar.com`).
2. Die Integration meldet sich mit `POST /openApi/sec/login` an (ein Schritt,
   RSA-verschlüsseltes Passwort) und speichert nur den entstandenen Access- und
   Refresh-Token.
3. Danach folgt **„Anlagen wählen“** — entfällt, wenn das Konto genau eine
   Anlage hat; die wird automatisch übernommen. Eine Anlage ohne erkennbaren
   Master oder eigenständigen Wechselrichter wird nicht angeboten, und ohne
   solche Anlage bricht der Flow mit einer klaren Meldung ab.
4. Home Assistant zeigt den Dialog **„Benennen und zuordnen“**: Gerät benennen
   und optional einen Bereich wählen. Das ist HA-eigene Logik – die Integration
   fragt diese Werte nicht noch einmal ab.

> **Token-Lebensdauer:** von der Cloud vorgegeben, derzeit rund drei Wochen. Die Integration erneuert den Token
> automatisch 60 s vor Ablauf. Erst wenn der Server den Refresh ablehnt (401/403), startet HA die erneute Anmeldung; 5xx und Timeouts gelten als Verbindungsfehler.
> Kein Passwort wird gespeichert.

---

## Automatisches Dashboard

Beim Einrichten eines Kontos legt die Integration automatisch ein
Lovelace-Dashboard in der Sidebar an. Es nutzt **alle** Sensoren des Kontos in
drei Ansichten; mit aktivierter Steuerung kommt eine vierte hinzu:

- **Übersicht:** Live-Leistung als Kacheln (Solar, Batterie, Netz, SoC),
  Leistungs- und SoC-Verlauf über 24 h sowie die Gerätemeldungen als Attribute
  (Laufmodus, letzte Meldung, Datenquelle, Seriennummer)
- **Energie:** alle sechs kWh-Zähler, Tages- und Monatsbilanzen, Leistungsbilanz
  über sieben Tage
- **Diagnose:** Gerätemodell, Status, Collector-Seriennummer, Betriebsmodus
  (Einstellung), die vier SOC-Grenzen und beide Stromgrenzen als Gauges und als
  vollständige Liste; diese Ansicht ist rein lesend
- **Steuerung** (nur mit der Option): Betriebsmodus und die sechs schreibbaren
  Grenzen

Das Dashboard kann über **Konfigurieren → „Dashboard in der Sidebar für dieses
Konto erstellen“** aktiviert oder deaktiviert werden. Details:
[how-to/dashboard.md](../how-to/dashboard.md).

---

## Energie-Dashboard

Die Integration stellt die benötigten `kWh`-Sensoren direkt bereit.
Im HA-Energie-Dashboard (**Einstellungen → Energie**) die passenden Sensoren wählen:

| Dashboard-Feld | Sensor |
| --- | --- |
| Solarproduktion | Solarenergie |
| Netzverbrauch | Netzbezug Energie |
| Rücklieferung | Netzeinspeisung Energie |
| Energie in die Batterie | Batterieladung Energie |
| Energie aus der Batterie | Batterieentladung Energie |

Der Hausverbrauch wird automatisch aus den übrigen Werten gebildet und muss nicht
separat zugeordnet werden. Die Integration liefert ihn zusätzlich als eigenen
Sensor `Hausverbrauch (kumuliert)`, der sich z. B. für eigene Karten nutzen lässt.

---

## Welche Cloud-Endpunkte werden verwendet?

Eine eigene Seite listet alle Endpunkte, die die Integration aufruft, was sie
sendet, welche Felder sie liest und wie weit sie jeweils umgesetzt sind — getrennt
nach „heute in Verwendung“ (hybrid seit 11.11.2026) und „vorbereitet, nicht
verbunden“: [API-Endpunkte](reference/api-endpoints.md).

---

## Optionen

Nach der Einrichtung über **Konfigurieren**:

| Option | Standard | Beschreibung |
| --- | --- | --- |
| Abfrageintervall | 60 s | Wie oft HA die Felicity Cloud abfragt (30–900 s) |
| Vorzeichen des Netzbezugs | Positiv = Bezug | Vorzeichen der Netzleistungs- und Energiesensoren |
| Dashboard in der Sidebar für dieses Konto erstellen | Ein | Automatisches Lovelace-Dashboard für dieses Konto |

Änderungen laden den Config Entry neu. Details: [how-to/options.md](../how-to/options.md).

---

## Fehlerverhalten

| Situation | Verhalten |
| --- | --- |
| Ein Messwert fehlt | Dieser Sensor wird `unknown` |
| HTTP 401/403 oder Token abgelaufen | `ConfigEntryAuthFailed` → erneute Anmeldung |
| Open API lehnt Token ab, Legacy akzeptiert es | Betroffener Endpunkt degradiert (Warnung): Legacy-Werte bleiben, Diagnose `unknown`, keine Reauth |
| Timeout / HTTP 5xx | `UpdateFailed` → alle Sensoren `unavailable` |
| Rate Limit (HTTP 429) | `UpdateFailed` → `unavailable`, nächster Versuch im Intervall |
| Demo-Modus | Simulierte Werte |
| Ungültige Zugangsdaten | Kein Fallback auf Demo |

---

## Mehrere Konten und Wechselrichter

Ein Config Entry steht für genau einen Wechselrichter. Mehrere Einträge laufen
vollständig unabhängig nebeneinander — pro Konto und Wechselrichter mit eigenem
Sensor-Set, eigenem Coordinator und eigenem Dashboard.
Details: [how-to/multi-account.md](../how-to/multi-account.md).

---

## Entwicklung

```bash
python -m venv .venv && .venv/Scripts/activate   # Windows
pip install -r requirements_test.txt
python scripts/check_repository.py
python -m pytest -q
python -m ruff check .
python -m ruff format --check .
```

---

## Lizenz

MIT – siehe [LICENSE](LICENSE).

## Mitwirken

Issues und Pull Requests: <https://github.com/felicity-solar/ha-felicity>

Bitte vor einem PR `check_repository.py`, `pytest` und `ruff` lokal ausführen.

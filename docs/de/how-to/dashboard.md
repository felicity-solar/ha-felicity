# Automatisches Dashboard

Die Integration legt beim Einrichten eines Accounts automatisch ein
Lovelace-Dashboard in der Sidebar an — eines pro Anlagen-Subentry. Ein
aggregiertes Dashboard („alle Anlagen") gibt es nicht mehr: Es zeigte die Werte
des ausgewählten Wechselrichters (Hosts) statt der Anlagenwerte und wurde am
17.12.2026 entfernt.

---

## Was das Dashboard enthält

Jedes Dashboard hat drei Ansichten und nutzt alle Sensoren des Kontos. Ist die
Steuerung aktiviert (Standard), erhält jedes schreibbare Gerät zusätzlich eine
bearbeitbare **Steuerung**-Ansicht (siehe unten und [controls](controls.md)).

### Übersicht

| Karte | Inhalt |
|---|---|
| **Kacheln** | Solar, Batterie, Netz und Ladezustand als `tile`-Karten mit Farbe und Icon |
| **Live-Leistung** | Solar PV, Batterie (+ laden / − entladen), Netz (+ Bezug / − Einspeisung), SoC |
| **Leistungsverlauf (24 h)** | 5-Minuten-Mittel für Solar, Batterie und Netz |
| **Batterieladezustand (24 h)** | SoC-Verlauf in Prozent |
| **Gerätemeldungen** | Attribute `work_mode`, `last_reported`, `source`, `device_sn` |

### Energie

| Karte | Inhalt |
|---|---|
| **Energiezähler (heute, kWh)** | Alle sechs Tages-kWh-Sensoren (Solar, Netzbezug/-einspeisung, Batterie laden/entladen, Hausverbrauch) |
| **Tagesenergie (7 Tage)** | Balkendiagramm der sechs Tageszähler: aktueller Tag als Live-Zählerstand, abgeschlossene Tage aus der Langzeitstatistik |
| **Monatsenergie (12 Monate)** | Balkendiagramm der sechs Monatszähler: aktueller Monat als Live-Zählerstand, abgeschlossene Monate aus der Langzeitstatistik |
| **Leistungsbilanz (7 Tage)** | Stundenmittel von Solar, Batterie und Netz |

### Diagnose

| Karte | Inhalt |
|---|---|
| **Hinweis** | Die Werte kommen aus der Open API und sind rein lesend |
| **Gerät** | Modell, Status, Collector-Seriennummer, Betriebsmodus (Einstellung) |
| **SOC-Grenzen** | Vier `gauge`-Karten (Netz/Generator, Start/Ende) |
| **Stromgrenzen** | Zwei `gauge`-Karten für maximalen Lade- und Entladestrom |
| **Alle Diagnosewerte** | Vollständige Liste aller zehn Diagnosesensoren |

Fehlt ein Wert, zeigt Home Assistant `unknown`; ein Konto ohne Open-API-Zugang
behält die Live- und Energiewerte, nur die Diagnose bleibt `unknown`.

Die sechs `gauge`-Karten hängen an einer `conditional`-Karte und erscheinen
erst, wenn ihre Entität einen Wert hat. Die Gauge-Karte von Home Assistant
rendert für `unknown` sonst dauerhaft „Entität ist nicht-numerisch“ — bei
Konten ohne Open-API-Zugang wäre die Diagnose-Ansicht damit eine Fehlerwand.
Die vollständige Liste darunter zeigt die Sensoren weiterhin als `unknown`.

### Steuerung (Cloud und lokales TCP)

Schreibbare Geräte erhalten eine bearbeitbare **Steuerung**-Ansicht mit
derselben `custom:felicity-controls-card` wie eine Cloud-Anlage. Sie zeigt den
Betriebsmodus (`select`) und die sechs schreibbaren Grenzen (`number`):

| Karte | Inhalt |
|---|---|
| **Hinweis** | Erst lesen, dann schreiben, zwei Writes pro Minute, Read-back nach 30 s, nur Master und Stand-alone |
| **Einstellungen** | Betriebsmodus, die vier Auto-Charge-SoC-Grenzen und die maximalen Lade-/Entladeströme mit **Speichern**-Schaltfläche |

Änderungen bleiben bis **Speichern** lokal im Formular; danach gehen alle
geänderten Felder in einer Anfrage raus. Eine lokale TCP-Anlage mit mehreren
Wechselrichtern erhält eine Steuerung-Ansicht pro schreibbarem Gerät, jeweils
mit eigenem `device_key`. Nach 30 Sekunden werden die Werte zurückgelesen;
bleibt ein Wert gleich, ist der Schreibvorgang gescheitert. Fehlende Werte
bleiben `unknown`, es wird nichts angenommen. Ohne schreibbare Steuerung
entfällt die Ansicht.

<!-- screenshot: auto-generated dashboard -->

---

## Dashboard aktivieren oder deaktivieren

### Beim ersten Einrichten

Das Dashboard wird standardmäßig beim Setup angelegt. Wenn du es nicht möchtest:

1. Nach dem Einrichten der Integration: **Konfigurieren** öffnen.
2. **„Dashboard in der Sidebar für dieses Konto erstellen“** deaktivieren → **OK**.
3. Das Dashboard wird aus der Sidebar entfernt.

<!-- screenshot: options toggle for dashboard -->

### Nachträglich aktivieren

1. **Einstellungen → Geräte & Dienste** → Felicity Energy-Karte → **Konfigurieren**.
2. **„Dashboard in der Sidebar für dieses Konto erstellen“** aktivieren → **OK**.
3. Der Config Entry lädt neu und das Dashboard erscheint sofort in der Sidebar.

### Nachträglich deaktivieren

Gleiche Schritte wie oben, Option ausschalten. Das Lovelace-Dashboard wird
aus der Sidebar entfernt und die gespeicherten Dashboard-Daten werden gelöscht.

---

## Ein Dashboard pro Anlage

Jede Anlage eines Kontos bekommt ihr eigenes Dashboard; der Name in der Sidebar
ist der Titel des Subentry. Das mitgelieferte Dashboard zeigt die Werte des
ausgewählten Wechselrichters; die `plant_*`-Summensensoren bleiben als Entities
verfügbar, sind aber nicht mehr Teil des Dashboards. Bei mehreren Config
Entries (z. B. zwei Felicity-Accounts oder Demo + echter Account) teilen sich die
Einträge keine Dashboards — jeder bringt seinen eigenen Satz mit. Die Option
`create_dashboard` entfernt oder erstellt alle gemeinsam.

<!-- screenshot: sidebar with two felicity dashboards -->

---

## Dashboard manuell anpassen

Das automatisch erstellte Dashboard ist ein normales Lovelace-Storage-Dashboard.
Es kann über **Drei-Punkte-Menü → Dashboard bearbeiten** frei angepasst werden.

> **Hinweis:** Wenn der Config Entry neu geladen wird (z. B. nach einer
> Optionsänderung), wird die Dashboard-Konfiguration mit den aktuellen
> Entity-IDs aktualisiert und **überschreibt manuelle Änderungen**.
> Eigene Anpassungen am besten in einem separaten Dashboard speichern.

---

## Technischer Hintergrund

Das Dashboard wird direkt im HA-Lovelace-System registriert — ohne manuellen
Eingriff in `.storage`-Dateien. Die URL hat die Form
`/felicity_energy-<entry-id-prefix>`, z. B. `/felicity_energy-01m67kzx`.

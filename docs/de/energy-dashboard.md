# Energie-Dashboard

Die Integration stellt alle benötigten `kWh`-Sensoren direkt bereit.
Es werden keine Template-Helper oder Riemann-Summen-Helper benötigt.

---

## Konfiguration

1. **Einstellungen → Energie** öffnen.
2. Die Felicity-Sensoren den jeweiligen Slots zuordnen:

| Dashboard-Feld | Sensor |
| --- | --- |
| Solarproduktion | Solarenergie |
| Netzverbrauch | Netzbezug Energie |
| Rücklieferung ins Netz | Netzeinspeisung Energie |
| Energie in die Batterie | Batterieladung Energie |
| Energie aus der Batterie | Batterieentladung Energie |

Der Hausverbrauch wird automatisch aus den übrigen Werten gebildet. Die Integration
stellt ihn zusätzlich als eigenen Sensor `Hausverbrauch (kumuliert)` bereit.

<!-- screenshot: energy dashboard configuration -->

---

## Ergebnis

<!-- screenshot: energy dashboard with felicity data -->

---

## Wie die Energiewerte berechnet werden

Mit Open-API-Zugang stammen die sechs Zähler aus dem **Tageswert des
Wechselrichters** (`deviceDataEnergy`, ein Gerät, ein Tag). Die API liefert den
laufenden Tageswert; der Sensor zeigt genau diesen Wert. Er steigt im Laufe des
Tages und springt um Mitternacht auf ~0 zurück. Home Assistant wertet den Sprung
als Zählerreset und führt die Langzeitsumme korrekt weiter.

Zuordnung (Kunde, 2026-11-20):

| Zähler | Feld |
| --- | --- |
| Solar PV | `generateEnergy` |
| Netzbezug | `gridInput` |
| Netzeinspeisung | `feedOutput` |
| Batterieladung | `batCharEnergy` |
| Batterieentladung | `batDisEnergy` |
| Hausverbrauch | `gridTiedEnergy` |

Ohne Open-API-Zugang integriert die Integration ersatzweise die
Momentanleistung (Trapezregel, `Leistung × Zeit`); das gilt auch, wenn das
Konto den Energie-Endpunkt nicht freigibt:

- Die Summen werden in `.storage/felicity_energy.<entry_id>.energy` gespeichert und
  überstehen Home-Assistant- und Container-Neustarts.
- Fehlt ein Leistungswert, wird für dieses Intervall keine Energie erfunden. Bei
  einer Lücke von mehr als `max(300 s, Poll-Intervall)` startet der Integrator neu,
  statt den alten Leistungswert über die Lücke zu extrapolieren.
- Batterieleistung wird intern in Laden und Entladen aufgeteilt, Netzleistung in
  Bezug und Einspeisung. Diese Kanäle sind immer physisch — nur die Anzeige der
  Leistungssensoren folgt der Option.

### Zähler nach den Updates 0.13.6–0.13.8

0.13.6 stellte die Live-Werte auf das ausgewählte Gerät um, 0.13.13
vervollständigt die Zähler: Sie zeigen den Tageswert aus `deviceDataEnergy` des
ausgewählten Wechselrichters – also die Zahl aus der Fsolar-App.

Bei einem Zähler-Reset (neuer `DATA_EPOCH`) löscht die Integration die
**Langzeit-Statistiken** der sechs Energie-Sensoren einmalig mit – sonst blieben
die alten, falschen Werte in den Diagrammen. Ist der Recorder nicht verfügbar,
passiert nichts; die Statistik lässt sich dann pro Entity unter
**Entwicklerwerkzeuge → Statistik** (*Statistik löschen*) zurücksetzen.

## Vorzeichen

Die Energiesensoren sind immer positiv und müssen nicht invertiert werden. Nur wenn
zusätzlich die **Leistungs**sensoren im Energie-Dashboard verwendet werden:

- Netzleistung: positiv = Bezug, negativ = Einspeisung.
- Batterieleistung: positiv = laden, negativ = entladen. Das Energie-Dashboard
  erwartet bei Batterieleistung teilweise die umgekehrte Richtung — dann die
  Invertieren-Option der UI nutzen oder das optionale Leistungsfeld leer lassen.
- Solarleistung: immer positiv.

## Demo-Instanz

Im Demo-Modus der Integration sind die nativen Energiesensoren bereits
im Energie-Dashboard vorkonfiguriert. Die tatsächlichen Entity-IDs hängen vom
Gerätenamen und der Sprache ab; im Energie-Dashboard werden die Sensoren über ihren
Anzeigenamen ausgewählt. Die Demo-Werte sind simuliert und die Zähler starten beim
ersten Setup bei 0.

## Fehlerbehebung

| Problem | Ursache / Lösung |
| --- | --- |
| Energiesensoren fehlen | Integration ist älter als 0.2.0; aktualisieren und Home Assistant neu starten. |
| Sensoren im Energie-Dashboard nicht auswählbar | Erste Statistik abwarten (5–10 min); unter **Entwicklerwerkzeuge → Statistik** prüfen. |
| Zähler bleibt bei 0 | Leistungssensoren prüfen; die Energiesensoren brauchen erfolgreiche Polls. |
| Werte springen oder starten neu | Config-Volume bzw. Energy-Store wurde gelöscht; `total_increasing` behandelt den Neustart als Reset. |
| Batterie-Energie vertauscht | Die Energiesensoren sind fest zugeordnet; prüfe, ob „Energie in die Batterie“ auf **Batterieladung Energie** und „Energie aus der Batterie“ auf **Batterieentladung Energie** zeigt. |
| Nach einem Release-Update fehlen Werte | Kurz warten, bis Container und Integration neu gestartet sind; die Summen werden aus dem Store wiederhergestellt. |

## Ältere Versionen

Vor 0.2.0 gab es nur Leistungssensoren; dort waren Template- und
Riemann-Summen-Helper nötig. Seit 0.2.0 entfällt das — die Helper können entfernt
werden, sobald die nativen Energiesensoren im Dashboard ausgewählt sind.

# Optionen ändern

**Problem:** Du möchtest das Polling-Intervall anpassen, das Vorzeichen der
Netzleistung korrigieren oder das automatische Dashboard aktivieren bzw. deaktivieren —
ohne die Integration neu einzurichten.

---

## Schritte

1. **Einstellungen → Geräte & Dienste** öffnen.
2. Die **Felicity Energy**-Karte finden.
3. Auf **Konfigurieren** klicken.
4. Gewünschte Option anpassen (siehe Tabelle unten).
5. **OK** klicken.

Der Config Entry wird sofort neu geladen. Alle Sensoren sind für einen Polling-Zyklus
`unavailable`, dann läuft alles wieder normal.

<!-- screenshot: options dialog -->

---

## Optionen

| Option | Standard | Bereich / Werte | Wirkung |
|---|---|---|---|
| **Abfrageintervall** | 60 s | 30–900 s | Wie oft HA die Felicity Cloud abfragt |
| **Vorzeichen des Netzbezugs** | Positiver Wert = Netzbezug | Positiv Import / Positiv Export | Kehrt das Vorzeichen aller Netz-Sensoren um |
| **Dashboard in der Sidebar für dieses Konto erstellen** | Ein | Ein / Aus | Lovelace-Dashboard für diesen Account anlegen oder entfernen |
| **Steuerung aktivieren (Einstellungen auf den Wechselrichter schreiben)** | Ein | Ein / Aus | Schreibende Entities (Betriebsmodus, SoC- und Stromgrenzen) anlegen; abschalten entfernt sie — siehe [controls.md](controls.md) |

---

## Hinweise

### Abfrageintervall

- **30 s** — maximale Aktualität; erhöht API-Traffic. Nur nutzen wenn die Felicity Cloud
  nicht mit HTTP 429 antwortet.
- **60 s** — Standardwert; passt gut zur Energie-Dashboard-Granularität.
- **300 s oder mehr** — reduziert API-Aufrufe; sinnvoll wenn viele andere Cloud-Integrationen laufen.

### Vorzeichen des Netzbezugs

Felicity-Wechselrichter reporten Netzleistung je nach Firmware unterschiedlich.
Wenn dein Netzsensor negative Werte beim Import und positive beim Export zeigt,
stelle die Option auf **Positiver Wert = Netzeinspeisung** um. Die Energiesensoren
(`grid_import_energy`, `grid_export_energy`) bleiben dabei immer physisch — nur
die Anzeige der Leistungssensoren folgt der Option.

### Dashboard

Wenn die Option deaktiviert wird, wird das bestehende Dashboard aus der Sidebar
entfernt und die gespeicherten Lovelace-Daten gelöscht. Beim erneuten Aktivieren
wird ein neues Dashboard mit aktuellen Entity-IDs erstellt.

Details zum Dashboard: [dashboard.md](dashboard.md).

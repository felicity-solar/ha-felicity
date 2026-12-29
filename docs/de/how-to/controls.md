# Steuerung aktivieren

**Problem:** Du möchtest Betriebsmodus, Lade-/Entladegrenzen oder den maximalen
Batteriestrom aus Home Assistant ändern, ohne die Felicity-App zu öffnen.

> **Standardmäßig aktiv.** Die Steuerung ist von Anfang an da und lässt sich in
> den Optionen jederzeit abschalten. Geschrieben wird erst beim Klick auf
> **Speichern**.

---

## Schritte

Die Steuerung ist standardmäßig aktiv. Pro Cloud-Anlage gibt es ein `select` und
sechs `number`-Entities (Kategorie *Konfiguration*) sowie die Ansicht
**Steuerung** im Dashboard. Lokale TCP-Geräte erhalten dieselben Entities und
dieselbe bearbeitbare **Steuerung**-Karte; eine Anlage mit mehreren
Wechselrichtern erhält eine Steuerung-Ansicht pro schreibbarem Gerät mit
eigenem `device_key`.

Zum Abschalten: **Einstellungen → Geräte & Dienste → Felicity Energy →
Konfigurieren** → **Steuerung aktivieren** ausschalten → speichern. Die
Entities und ihre Registry-Einträge werden entfernt.

---

## Änderungen speichern

Im Dashboard die Ansicht **Steuerung** öffnen, Regler verschieben und
**Speichern** drücken. Das Formular hält die Änderungen lokal; vorher wird nichts gesendet.
Alle geänderten Felder gehen in **einer** Anfrage raus, danach liest die
Integration die Werte nach 30 Sekunden zurück.

Fortgeschrittene können denselben Batch-Service direkt aufrufen:
`felicity_energy.set_settings` mit `entry_id`, `plant_id` und einem
`settings`-Objekt.


### Geräteseite vs. Dashboard-Karte

Die sechs Zahlen und die Modusauswahl stehen auch auf der Geräteseite
(*Konfiguration*). Eine Änderung dort wird **sofort** geschrieben — das ist das
Verhalten von Home-Assistant-Entitäten: das Setzen einer Entität ruft ihren
Dienst auf.

Wer einen Bestätigungsschritt will, nutzt die Ansicht **Steuerung** im
Dashboard: Sie sammelt alle Änderungen lokal, zeigt sie als offen an und sendet
sie gemeinsam beim Klick auf **Speichern**. Derselbe Sammelaufruf steht als
Dienst `felicity_energy.set_settings` zur Verfügung.

## Was geschrieben wird

| Entity | Feld | Grenzen (Fallback) |
|---|---|---|
| Betriebsmodus | `operatedMode` | Labels vom Gerät |
| Netzladung Start-/Stopp-SoC | `gridAutoStartChargeSoc`, `gridAutoExitChargeSoc` | 0–100 % / 5–100 % |
| Generator Start-/Stopp-SoC | `genAutoStartChargeSoc`, `genAutoExitChargeSoc` | 0–100 % / 5–100 % |
| Max. Ladestrom | `batteryMaxChargedCurrent` | 0–55 A |
| Max. Entladestrom | `batteryMaxDischargeCurrent` | 0–55 A |

Die tatsächlichen Grenzen und die Modus-Bezeichnungen kommen vom Gerät
(`deviceSetting/params`). Meldet das Gerät keine Bezeichnungen und ist die
Modellfamilie nicht bestätigt, entsteht **kein** Modus-Select; unter
**Einstellungen → Reparaturen** erscheint ein Hinweis mit Modell und
Seriennummer. Die Zahlen-Entities bleiben verfügbar. Lokales TCP nutzt das
verifizierte Registerprofil (`modbus_profiles.py`); bei IVGM8K gelten die
dokumentierten Grenzen und die Einzelgerät-Rolle `standalone`, da das Protokoll
kein Rollenregister kennt. Die Bereichsprüfung erfolgt weiter lokal und der
Wert wird nach 30 s vom Gerät zurückgelesen.

---

## Regeln, die die Integration einhält

- **Erst lesen:** Ist der Wert schon gesetzt, wird nichts gesendet und kein
  Kontingent verbraucht.
- **Nur Master und Stand-alone.** Slaves und unbekannte Rollen werden lokal
  abgelehnt.
- **Maximal zwei Schreibvorgänge pro Minute und Gerät.**
- **Nur das geänderte Feld** geht an das Gerät bzw. die Cloud.
- **Keine erfundenen Werte:** Nach 30 Sekunden wird zurückgelesen. Bleibt der
  Wert gleich, ist der Schreibvorgang gescheitert — die Entity zeigt weiter den
  tatsächlich gemeldeten Wert.

Schreibbefehle an einen Master wirken auf die gesamte Master-Slave-Gruppe.

---

## Wenn etwas nicht geht

| Beobachtung | Ursache / Lösung |
|---|---|
| Kein `select` für den Modus | Modellfamilie nicht bestätigt und `params` liefert keine Labels → Repair-Issue beachten, Modell/Serie in einem GitHub-Issue melden |
| Keine Steuerungs-Entities | Option **Steuerung aktivieren** ist aus |
| „Device … is a slave“ | Das konfigurierte Gerät ist ein Slave; nur der Master ist schreibbar |
| „At most 2 writes per 60 s“ | Rate-Limit; eine Minute warten |
| Wert springt nach dem Setzen zurück | Das Gerät hat den Wert nicht übernommen (Bereich, Modell, offline) |
| „Device role is unknown“ | `devices/list` lieferte keine Rolle; Gerät neu laden, sonst Support |
| „Could not read the current setting“ | der Ist-Wert konnte nicht gelesen werden; es wurde nichts gesendet — Verbindung/Token prüfen und erneut versuchen |
| „Nicht übernommen: …“ | das Gerät meldet den gesendeten Wert nach 30 s nicht; das Formular zeigt den tatsächlichen Wert |
| Ein Feld zeigt „unbekannt“ | das Gerät liefert dafür keinen Wert; es ist keine 0 und nichts wurde angenommen |
| Start-SoC ist nicht unter Stopp-SoC | Start-Schwelle unter die Stopp-Schwelle setzen; es wurde nichts gesendet |

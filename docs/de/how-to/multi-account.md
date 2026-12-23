# Mehrere Felicity-Accounts oder Wechselrichter überwachen

**Problem:** Du hast mehrere Felicity-Accounts oder ein Konto mit mehreren
Wechselrichtern und möchtest separate Sensor-Sets in Home Assistant.

---

## Zweiten Account hinzufügen

Jeder Config Entry ist eine vollständig eigenständige Instanz der Integration
mit eigenem Sensor-Set, eigenem Coordinator und eigenem Dashboard. Es gibt keine
Begrenzung der Anzahl.

1. **Einstellungen → Geräte & Dienste** öffnen.
2. **+ Integration hinzufügen** → **Felicity Energy** suchen.
3. Setup-Flow mit den Zugangsdaten des zweiten Accounts durchlaufen.
4. HA erstellt automatisch:
   - Neues Sensor-Set (Entity-IDs aus dem Titel des Config Entries abgeleitet)
   - Ein eigenes Lovelace-Dashboard in der Sidebar (wenn die Option aktiviert ist)

<!-- screenshot: two felicity cards in integrations page -->

---

## Dashboards pro Account

Jeder Account bekommt beim Einrichten automatisch ein eigenes Dashboard in der
Sidebar — z. B. „Felicity Energy (Demo)" und „Felicity SN12345". So kannst du
die Werte jedes Systems getrennt beobachten ohne eigene Dashboards manuell bauen
zu müssen.

Das Dashboard kann pro Account über **Konfigurieren →
„Dashboard in der Sidebar für dieses Konto erstellen“** aktiviert oder deaktiviert
werden. Details: [dashboard.md](dashboard.md).

---

## Einträge unterscheiden

HA benennt den Config Entry nach der Seriennummer des erkannten Geräts. Bei
Bedarf umbenennen:

1. **Einstellungen → Geräte & Dienste** → Integrationskarte → Drei-Punkte-Menü
   → **Umbenennen**.
2. Beschreibenden Namen eingeben (z. B. „Felicity Süddach").

Entity-IDs werden beim ersten Anlegen vergeben. Wird **das Gerät** umbenannt,
leitet Home Assistant die automatisch vergebenen Entity-IDs neu ab; das
mitgelieferte Dashboard wird dabei automatisch mitgeschrieben. Wird nur eine
einzelne Entity unter **Einstellungen → Entitäten** umbenannt, bleibt ihre ID
unverändert.

---

## Ein Eintrag pro Konto, ein Subentry pro Anlage

Jeder Config Entry steht für **ein Felicity-Konto**. Jede Anlage des Kontos wird
ein eigenes Subentry: eigenes Gerät, eigenes Sensor-Set, eigenes Dashboard. Die
Anlagen-ID ist Teil der `unique_id` des Subentrys; der Konto-Fingerabdruck (Basis-
URL und E-Mail) macht den Eintrag eindeutig.

- Dasselbe Konto lässt sich nicht zweimal einrichten — der zweite Versuch wird
  als „bereits konfiguriert“ abgebrochen. Dieselbe E-Mail darf aber auf beiden
  Cloud-Knoten existieren: das sind zwei Konten und damit zwei Einträge.
- Weitere Anlagen desselben Kontos kommen später unter **Einstellungen →
  Geräte & Dienste → Felicity Energy** über **Anlage hinzufügen** (der +-Button
  neben **Gerät hinzufügen**) oder über das Drei-Punkte-Menü des Eintrags dazu;
  bereits verbundene Anlagen werden nicht erneut angeboten.
- Eine Anlage wird nur angeboten, wenn sich ein Master oder ein eigenständiger
  Wechselrichter dafür bestimmen lässt. Sonst wird sie übersprungen (Hinweis im
  Log), statt ein beliebiges Gerät anzuhängen.

---

## Energie-Dashboard mit mehreren Quellen

Das HA-Energie-Dashboard unterstützt mehrere Solar-, Batterie- und Netzquellen.
Unter **Einstellungen → Energie** die Sensoren jedes Config Entries in die
passenden Slots eintragen.

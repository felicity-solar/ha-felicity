# Erneute Anmeldung nach fehlgeschlagenem Token-Refresh

**Problem:** Home Assistant zeigt für die Integration Felicity Energy das Banner
„Erneute Authentifizierung erforderlich“, oder alle Felicity-Sensoren sind
`unavailable` und im Protokoll steht `ConfigEntryAuthFailed`.

---

## Wann passiert das?

Die Integration speichert einen Access- und einen Refresh-Token aus der
Felicity-Cloud-Anmeldung. Den Access-Token erneuert sie 60 s vor Ablauf. Eine
erneute Anmeldung ist nur nötig, wenn dieser Refresh scheitert — etwa weil der
Refresh-Token abgelaufen ist, das Passwort geändert wurde oder Felicity die
Sitzung serverseitig beendet hat. Die Integration fällt nie auf den Demo-Modus
zurück und erfindet keine veralteten Werte.

---

## Schritte

1. **Einstellungen → Geräte & Dienste** öffnen.
2. Die **Felicity Energy**-Karte mit dem Warnhinweis suchen.
3. Im Banner auf **Erneute Authentifizierung erforderlich** klicken.
4. Den Dialog **Zugangsdaten für Felicity Energy erneuern** bestätigen.
5. E-Mail-Adresse und Passwort des Felicity-Cloud-Kontos eingeben.
6. **Bestätigen**.

(Um die Zugangsdaten *vor* einer Warnung zu erneuern, **Neu konfigurieren** im
Drei-Punkte-Menü verwenden — siehe nächster Abschnitt. Das öffnet das
Anmeldeformular direkt, ohne den Bestätigungsdialog.)

Home Assistant führt vor dem Speichern eine echte Anmeldung an der Felicity
Open API durch. Werden die Zugangsdaten abgelehnt, bleibt der Dialog mit einer
Fehlermeldung offen; der bestehende Eintrag und seine Sensoren bleiben
unberührt.

---

## Jederzeit neu anmelden (ohne Warnung)

Die erneute Authentifizierung erscheint erst, wenn ein Poll mit
`ConfigEntryAuthFailed` gescheitert ist. Wer früher neue Zugangsdaten will — etwa
nach einer Passwortänderung bei Felicity oder um die Sitzung vor Ablauf zu
verlängern — nutzt **Neu konfigurieren**:

1. **Einstellungen → Geräte & Dienste → Felicity Energy**.
2. Drei-Punkte-Menü → **Neu konfigurieren**.
3. Das Anmeldeformular öffnet sich direkt (ohne Bestätigungsschritt):
   E-Mail-Adresse und Passwort eingeben, dann **Bestätigen**.

Der Eintrag behält seine Identität: Entity-IDs, Historie und Dashboard bleiben
unangetastet. **Neu konfigurieren** meldet sich nur am **selben** Konto an —
Entity-IDs und die persistierten kWh-Summen hängen am Eintrag, ein
Kontowechsel wird deshalb nicht unterstützt; für ein anderes Konto eine neue
Integration anlegen. Einzige Ausnahme ist ein aus 0.2.x migrierter Eintrag, der
nie eine E-Mail-Adresse gespeichert hat: er übernimmt einmalig das eingegebene
Konto.

---

## Nach der erneuten Anmeldung

Alle Sensoren laufen im nächsten Abfrageintervall (Standard 60 s) wieder normal.
Es werden nur die gespeicherten Tokens ersetzt, die Entity-Historie bleibt
erhalten.

---

## Häufige erneute Anmeldungen vermeiden

Die Lebensdauer des Tokens gibt die Cloud vor (derzeit rund drei Wochen); die
Integration erneuert ihn automatisch. Eine erneute Anmeldung wird nötig, wenn:

- der Refresh-Token abläuft (die Integration war länger offline als seine
  Lebensdauer),
- das Passwort des Felicity-Cloud-Kontos geändert wird,
- Felicity die Sitzung serverseitig rotiert oder beendet.

Die Felicity Cloud veröffentlicht keinen Endpunkt für langlebige Tokens; ein
dauerhaft hinterlegtes Zugangsdatum gibt es daher nicht.

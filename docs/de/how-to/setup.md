# Installation & Setup

## Voraussetzungen

- Home Assistant 2025.1 oder neuer
- Zugang zur Felicity Cloud (`shine.felicitysolar.com`) **oder**
  Netzwerkzugang zum Modbus-TCP-Port der Wechselrichter (Standard 502)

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

<!-- screenshot: integration search -->

---

## Einrichtung

### Welches Passwort wird gebraucht?

Die Integration meldet sich mit dem **Open-API-Passwort** an, nicht mit dem
FSolar-App-Passwort. Felicity gibt es pro Konto frei, nach einem
Freigabeschritt:

1. Bei Felicity (Support oder Installateur) den **Open-API-Zugang** für das
   Konto beantragen. Endkunden können das nicht selbst im Portal einstellen.
2. Felicity gibt das Konto frei und teilt dem Antragsteller das
   **Open-API-Passwort** mit. Es ist ein anderer Wert als das FSolar-App-Passwort.
3. E-Mail-Adresse des Kontos und dieses Passwort in Home Assistant eintragen.

Das App-Passwort funktioniert weiterhin für die FSolar-App und das Web-Portal,
die API lehnt es aber ab (`Code 1002006`). Während der Testphase von Felicity
lässt sich das Passwort anfordern, indem man die Konto-Adresse an den Support
schickt.

### Mit E-Mail und Passwort anmelden

1. Integration hinzufügen.
2. **Verbindungsart**: **Felicity Cloud** (Standard) oder **Lokales TCP** →
   **Bestätigen**. **Lokales TCP** führt stattdessen zu
   [Lokales Modbus-TCP](#lokales-modbus-tcp); die Cloud-Felder erscheinen dort
   nicht.
3. **Cloud-Anmeldung** (nur Felicity Cloud) fragt in einem zweiten Dialog ab:
   - **Server**: den Felicity-Cloud-Knoten wählen, auf dem das Konto registriert
     ist — **International** (Standard) oder **Europe**. Maßgeblich ist das
     Konto, nicht der Standort der Home-Assistant-Instanz: Konten aus dem
     europäischen Portal liegen auf dem Europe-Knoten. Ein falscher Knoten
     erscheint als „diese Client-Generation wurde abgelehnt"
     (`server_upgrade_required`), nicht als falsches Passwort.
   - **Anmeldeverfahren**: Anmeldung mit E-Mail/Passwort.
   - **E-Mail-Adresse** und **Open-API-Passwort** des Felicity-Cloud-Kontos.
     Siehe [Welches Passwort wird gebraucht?](#welches-passwort-wird-gebraucht).

   → **Bestätigen**.
4. **Anlagen wählen** — nur wenn das Konto mehr als eine Anlage hat. Bei genau
   einer Anlage übernimmt die Integration sie automatisch. Ein Config Entry
   steht für das Konto, je Anlage entsteht ein Subentry; eine Anlage ohne
   erkennbaren Master oder eigenständigen Wechselrichter wird nicht angeboten.
   Hat das Konto gar keine solche Anlage, sagt der Flow das und bricht ab.
4. Danach zeigt Home Assistant den eigenen Dialog **„Benennen und zuordnen“**:
   Gerät benennen und optional einen Bereich wählen. Der Dialog gehört zu Home
   Assistant, nicht zur Integration — die Integration erhebt nur die Zugangsdaten.
   Weitere Anlagen lassen sich später unter **Einstellungen → Geräte & Dienste →
   Felicity Energy** über **Anlage hinzufügen** ergänzen (der +-Button neben
   **Gerät hinzufügen**).

<!-- screenshot: login form -->
<!-- screenshot: HA-Dialog "Benennen und zuordnen" -->

> **Passwortbehandlung:** Das Passwort wird einmalig für die Anmeldung genutzt
> und über TLS übertragen; zusätzlich wird es mit dem öffentlichen Schlüssel von
> Felicity RSA-verschlüsselt, bevor es Home Assistant verlässt.
> Gespeichert werden nur Access- und Refresh-Token
> im Config Entry.

> **Knoten-Hosts:** alle `/openApi/**`-Aufrufe (Login, Refresh und Daten) laufen
> für International auf `open-api.felicitysolar.com` und für Europe auf
> `open-api-eu.felicitysolar.com`. Die `shine-api(-eu)`-Hosts bleiben nur aus
> Abwärtskompatibilität erhalten. Der Knoten ist pro Eintrag fest; zum Wechseln
> den Eintrag löschen und das Konto neu hinzufügen.

### Lokales Modbus-TCP

Ein YAML-`modbus`-Hub ist nicht nötig: die Integration öffnet die Verbindung
selbst.

1. Integration hinzufügen → **Verbindungsart: Lokales TCP** → **Bestätigen**.
   Das verifizierte Registerprofil `ivgm8k_v1` (Felicity IVGM8K) ist Teil der
   Integration; nur wenn gar kein verifiziertes Profil registriert ist,
   antwortet bereits dieser erste Dialog mit `no_verified_profiles` und das
   Geräteformular bleibt geschlossen.
2. Pro Wechselrichter eintragen:
   - **IP-Adresse** und **Port** (Standard 502) des Wechselrichters,
   - **Anlagenname**: Geräte mit gleichem Namen werden zu einer Anlage
     zusammengefasst,
   - **Modbus-Unit** (optional, Standard 1) und **Gerätename** (optional).

   Falsche Eingaben erscheinen am jeweiligen Feld (`invalid_host`,
   `invalid_port`, `invalid_unit_id`); ein Adresspaar, das ein vorhandener
   Eintrag bereits nutzt, wird mit `endpoint_taken` abgelehnt.
3. Der Dialog liest das Gerät einmal und ordnet das Registerprofil über das
   gemeldete Modell zu. Ohne eindeutiges verifiziertes Profil bricht der Flow
   mit `modbus_profile_unmatched` (bzw. `no_verified_profiles`, wenn gar kein
   Profil registriert ist) ab, statt ein Registerlayout zu raten; eine nicht
   erreichbare Adresse meldet `modbus_cannot_connect`. Das IVGM8K-Dokument
   enthält kein Modell-String-Register, daher gilt `ivgm8k_v1` derzeit für das
   einzige verifizierte Layout; ein zweites Modell braucht ein eigenes Profil
   und ein modellunterscheidendes Register.
4. Für weitere Wechselrichter wiederholen (**Weiteres Gerät hinzufügen?**);
   der Bestätigungsschritt zeigt die zusammengefassten Anlagen vor dem Anlegen
   des Eintrags.

Weitere Wechselrichter lassen sich später über das Subentry-Menü des Eintrags
hinzufügen.

### Wenn die Anmeldung abgelehnt wird

„Die Zugangsdaten wurden abgelehnt“ (`invalid_auth`) kommt von der Felicity
Cloud selbst: unbekannte E-Mail-Adresse, falsches Passwort, ein nach mehreren
Fehlversuchen gesperrtes Konto oder ein Konto auf dem anderen Knoten. Die
einzeilige Warnung im Home-Assistant-Protokoll nennt die Antwort der Cloud, z. B.
`Felicity Cloud rejected the login (code=1002006, message=Wrong password)`.
Antwortet die Cloud mit einem anderen Fehler (`api_error`), betrifft er nicht
die Eingabe — dann Protokoll und Integrationsversion prüfen.

### Demo-Modus

Demo-Einträge (simulierte Werte, keine Zugangsdaten) legt die Provisionierung
der Vorschau-Umgebung an, nicht der Einrichtungsdialog — der Dialog bietet nur
**Felicity Cloud** und **Lokales TCP**. Sobald ein solcher Eintrag existiert,
entstehen die Sensoren sofort mit simulierten Werten.

<!-- screenshot: connection type selection -->

---

## Nach der Einrichtung

- Zehn Sensoren sind sofort verfügbar.
- Ein Dashboard erscheint automatisch in der Sidebar (standardmäßig aktiv, in den Optionen abschaltbar).
- Die Sensoren können im [Energie-Dashboard](../energy-dashboard.md) verwendet werden.

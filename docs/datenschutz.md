---
title: Datenschutzerklärung
---

# Datenschutzerklärung

Stand: 9. Dezember 2026. Gilt für die Tabelle „Pokémon-Sammlung“ (Google-Sheets-Vorlage mit Apps-Script) und den Kartenscanner (Kartenscanner.exe) aus [github.com/studiobaeric/collection-sheet](https://github.com/studiobaeric/collection-sheet).

## Kurz gesagt

Der Entwickler bekommt keine Daten von dir. Es gibt keinen Server des Entwicklers, kein Nutzerkonto, keine Werbung und keine Statistik. Deine Sammlung liegt in deiner eigenen Google-Tabelle, Fotos und Ordnerseiten bleiben auf deinem PC.

## Google-Anmeldung im Kartenscanner

- Der Kartenscanner fragt nur das Recht `drive.file` an. Damit sieht und ändert er nur die Tabelle, die du in Googles Datei-Auswahl auswählst, nicht deine anderen Dateien.
- Er schreibt Anfragen (welche Karte in welchem Ordner ist) in das Blatt „Kartenscanner-Eingang“ dieser Tabelle und liest die Antworten dort. Das Skript deiner Tabelle trägt die Karten ein.
- Das Anmelde-Token speichert er nur auf deinem PC, mit Windows (DPAPI) für dein Windows-Konto verschlüsselt. Es wird an niemanden außer Google geschickt.
- Mit **Abmelden** im Kartenscanner oder unter [myaccount.google.com/connections](https://myaccount.google.com/connections) entziehst du den Zugriff jederzeit.
- Die Nutzung von Daten, die der Kartenscanner über Google-APIs erhält, hält sich an die [Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy), einschließlich der Limited-Use-Anforderungen. Die Daten werden nur für die oben beschriebene Funktion verwendet, nicht weitergegeben, nicht verkauft und nicht für Werbung oder das Training von KI-Modellen genutzt.

## Welche Dienste beteiligt sind

- **Google** (Sheets, Drive, Apps Script, Anmeldung): Deine Tabelle liegt in deinem Google-Konto. Es gilt die [Datenschutzerklärung von Google](https://policies.google.com/privacy).
- **tcgdex.net**: Kartendaten, Bilder und Preise werden von dort abgerufen (Karten-IDs und Namen, keine persönlichen Daten).
- **GitHub**: Der Kartenscanner lädt Kartendaten und Programmversionen von GitHub, und die Tabelle prüft dort, ob es eine neue Version gibt. Dabei sieht GitHub wie jeder Webserver deine IP-Adresse.
- **Handy und PC** sprechen nur in deinem Heimnetz miteinander. Fotos verlassen den PC nicht.

## Kontakt

Fragen zum Datenschutz bitte als [Issue auf GitHub](https://github.com/studiobaeric/collection-sheet/issues).

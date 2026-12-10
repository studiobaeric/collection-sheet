# Google-Cloud-Projekt für den Kartenscanner (einmalig, #81)

Seit 1.3.3 meldet sich der Kartenscanner mit Google an und schreibt über die Sheets-API in die Tabelle. Dafür braucht er einen OAuth-Client aus einem Google-Cloud-Projekt. Das Projekt richtest nur du (Eric) einmal ein. Alle Nutzer melden sich dann bei diesem Projekt an.

Der Kartenscanner verlangt nur das Recht `drive.file`, also Zugriff auf die Dateien, die man in Googles Datei-Auswahl wählt. Das Recht gilt als nicht sensibel. Google prüft die App dafür nicht, und es gibt keine Grenze von 100 Nutzern.

## 1. Projekt und APIs

1. [console.cloud.google.com](https://console.cloud.google.com) mit dem Konto öffnen, dem das Projekt gehören soll. Oben **Projekt auswählen > Neues Projekt**, Name z. B. `Kartenscanner`.
2. **APIs und Dienste > Bibliothek**: **Google Sheets API** aktivieren, danach **Google Picker API**.

## 2. Google Auth Platform

Unter **APIs und Dienste > OAuth-Zustimmungsbildschirm** (heißt jetzt **Google Auth Platform**):

1. **Branding:** App-Name `Kartenscanner`, deine E-Mail als Support- und Entwickler-Kontakt. Kein Logo hochladen, denn ein Logo braucht eine Prüfung durch Google. Für „In Produktion“ will Google eine Startseite und eine Datenschutzerklärung. Beide liegen in `docs/` und erscheinen über GitHub Pages (Repo **Settings > Pages**: „Deploy from a branch“, Ordner `/docs`):
   - Startseite: `https://studiobaeric.github.io/collection-sheet/`
   - Datenschutzerklärung: `https://studiobaeric.github.io/collection-sheet/datenschutz.html`
   - Autorisierte Domain: `studiobaeric.github.io`
2. **Zielgruppe:** Nutzertyp **Extern**. Dann **App veröffentlichen**, damit der Status **In Produktion** ist. Im Status **Test** laufen Anmeldungen nach 7 Tagen ab, und nur eingetragene Testnutzer dürfen sich anmelden.
3. **Datenzugriff:** **Bereiche hinzufügen oder entfernen**, dann `https://www.googleapis.com/auth/drive.file` wählen („Bestimmte Google Drive-Dateien sehen, bearbeiten, erstellen und löschen, die Sie mit dieser App verwenden“) und speichern. Sonst nichts.
4. **Clients > Client erstellen:** Anwendungstyp **Desktop-App**, Name z. B. `Kartenscanner.exe`. Die Weiterleitung an `http://127.0.0.1:8770/google` muss man bei Desktop-Apps nicht eintragen. **Client-ID** und **Clientschlüssel** kopieren.

## 3. In GitHub hinterlegen

Im Repo unter **Settings > Secrets and variables > Actions > New repository secret** zwei Secrets anlegen:

- `KARTENSCANNER_GOOGLE_ID`: die Client-ID (endet auf `.apps.googleusercontent.com`)
- `KARTENSCANNER_GOOGLE_SECRET`: den Clientschlüssel

Der exe-Bau (Workflow Kartendaten, Job „exe“) schreibt beide in die exe. Fehlen sie, bricht der Bau mit einem Hinweis ab. Ins Repo kommen sie nicht. Aus der exe lassen sie sich zwar auslesen, aber bei Desktop-Apps gilt der Clientschlüssel laut Google ohnehin nicht als geheim.

Zum Ausprobieren ohne exe setzt du dieselben Werte als Umgebungsvariablen `KARTENSCANNER_GOOGLE_ID` und `KARTENSCANNER_GOOGLE_SECRET`.

## Gut zu wissen

- Beim Anmelden zeigt Google den Hinweis, dass „Kartenscanner“ auf ausgewählte Dateien zugreifen will. Danach öffnet sich die Datei-Auswahl.
- Ein Nutzer entzieht den Zugang unter [myaccount.google.com/connections](https://myaccount.google.com/connections) oder am PC mit **Abmelden**.
- Wird der Clientschlüssel neu erzeugt, die Secrets ersetzen und die exe neu bauen. Bestehende Anmeldungen gelten dann nicht mehr, und jeder meldet sich einmal neu an.

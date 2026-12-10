# Eine neue Version veröffentlichen

Die Tabellen lesen `releases/channel.json` vom Branch `main` über `raw.githubusercontent.com`. Deshalb muss das Repo **öffentlich** sein, sonst bekommen die Tabellen nur „404“. Code laden die Tabellen nicht: Google erlaubt einem Skript in einer Tabelle nicht, sich selbst zu ersetzen (die Apps-Script-API ist im versteckten Standard-Projekt jedes Skripts gesperrt, getestet am 21.10.2026). Eine neue Version kommt als Kopie der **Vorlage**. Deshalb muss die Vorlage auf der neuen Version sein, bevor der Kanal sie ankündigt. Von außen lässt sich der Code ersetzen: So schreibt der Job „Vorlage“ ihn auf Knopfdruck in die Vorlage (Abschnitt „Code automatisch in die Vorlage“).

## Ablauf

1. In `src/Code.gs` die Konstante `TOOL_VERSION` erhöhen:
   - Fehlerbehebung: `1.0.0` → `1.0.1`
   - Neue Funktion: `1.0.1` → `1.1.0`
   - Vorabversion für Freiwillige: `1.1.0-beta.1`, `1.1.0-beta.2` …, danach `1.1.0`

   Die Version steht außerdem oben in jeder Script- und HTML-Datei (Kopfkommentar „Pokémon-Sammlung · Version …“) und, außer in Code.gs, in einer Versions-Konstante (`UPDATE_FILE_VERSION`, `IMPORT_FILE_VERSION` in parts/00_shared.gs, `UI_FILE_VERSION`, `impFileVersion`). Mit den Konstanten merkt das Tool selbst, wenn eingefügte Dateien nicht zusammenpassen (#35). Beides schreibt Schritt 3 selbst; nur nachziehen: `node tools/release.js --stamp` (danach `sh build_import.sh`).
2. `SCHEMA_VERSION` nur erhöhen, wenn sich das Format des Blatts „Daten“ ändert (mit Umstellung in `migrateSchema_`). Die Übernahme stellt alte Daten dann selbst um. Eine ältere Version kann eine Tabelle mit neuerem Datenformat nicht übernehmen.
3. In [`CHANGELOG.md`](../CHANGELOG.md) oben einen Abschnitt `## [1.1.0]` anlegen (ohne Datum) und darunter je Neuerung einen Punkt `- …`: ein kurzer Stichpunkt (höchstens 70 Zeichen, kein ganzer Satz), aus Sicht der Nutzer, einfacher Text ohne Markdown, ohne Punkt am Ende. Längere Punkte meldet das Werkzeug als Hinweis. Das sind die Release-Notizen. Dann den Kanal schreiben:

   ```sh
   node tools/release.js
   ```

   Das Werkzeug trägt das Datum in `CHANGELOG.md` ein (heute, mit `--date 2026-10-21` ein anderes), schreibt die Punkte nach `releases/channel.json`, gleicht dort Notizen und Datum der älteren Versionen mit `CHANGELOG.md` ab und setzt die Version oben in die Script- und HTML-Dateien. Eine Version mit Bindestrich (`1.1.0-beta.1`) wird automatisch als Vorabversion eingetragen, `--prerelease` und `--final` legen es ausdrücklich fest. Eine Vorabversion braucht ihre eigene Vorlage: `--template https://docs.google.com/spreadsheets/d/<ID>/copy`. Für die erste Vorabversion gibt es die noch nicht: zuerst anlegen (Abschnitt „Die Vorlage“, Schritte 1 bis 3) oder den Befehl danach mit `--template` wiederholen. Ruft man das Werkzeug für dieselbe Version noch einmal auf, bleiben Datum, Vorabversion und Vorlage; die Notizen kommen immer aus `CHANGELOG.md`. Eine Notiz ändern: in `CHANGELOG.md` ändern und das Werkzeug noch einmal laufen lassen. `npm test` und `node tools/release.js --check` melden, wenn der Kanal, `CHANGELOG.md` oder ein Kopfkommentar nicht zur Version im Code passt (Exit 1). Fehlt für die Version eine Vorlage, gibt `--check` nur einen Hinweis aus: Dann zeigen die Tabellen „Neue Version holen“ nicht.
4. `npm test` muss grün sein (erst nach Schritt 3: Ein Test prüft, dass der Kanal zur Version passt).
5. Committen, pushen, Pull Request, Tests grün, Review. Die Tests laufen auch auf GitHub ([`.github/workflows/test.yml`](../.github/workflows/test.yml)) bei jedem Push auf `version/…` oder `main` und bei jedem Pull Request nach `main`: `npm test`, dazu `sh build_import.sh` (danach muss `src/Import.gs` unverändert sein) und `node tools/release.js --check`. Ein roter Lauf heißt: nicht mergen.
6. **Vor dem Mergen** die Vorlage auf die neue Version bringen. Wenn die Tests grün sind und am Code nichts mehr fehlt: auf GitHub **Actions > Tests > Run workflow**, den Branch `version/…` wählen, Haken bei „vorlage“ setzen und starten (Abschnitt „Code automatisch in die Vorlage“). Ist der Lauf grün und zeigt „Vorlage hat Version …“ mit der neuen Version, in der Vorlage **Pokémon > Karten erfassen** öffnen: Erst das bringt ihre Blätter auf die neue Version und trägt `CODE_VERSION` ein, vorher kopiert „Neue Version holen“ sie nicht. Kommt danach noch ein Commit auf den Branch, beides wiederholen: Die Versionsnummer bleibt gleich, also merkt das niemand. Aus demselben Grund baut Karten erfassen die Blätter der Vorlage dann nicht neu auf: Hat der Commit etwas an den Blättern geändert (Formeln, Spalten, Dashboard), in der Vorlage zusätzlich **Pokémon > Ansicht neu aufbauen**. Neue Tabellen übernehmen die Blätter der Vorlage seit 1.3.4 so, wie sie sind, und bauen sie nicht noch einmal auf (#87). Ohne den Job den Code von Hand einfügen (Abschnitt „Die Vorlage“, Schritt 5), mit dem Code aus dem Ordner `src` des Pull-Request-Branchs: Der Tag entsteht erst nach dem Mergen. Bei einer Vorabversion nur ihre eigene Vorlage (die bei `--template`, von Hand), die Hauptvorlage bekommt nur fertige Versionen. Sobald `channel.json` auf `main` steht, sehen alle Tabellen die Version und kopieren die Vorlage.
7. Mergen, dann den Merge-Commit taggen. Die Anleitung „Von Hand aktualisieren“ verweist auf die Tags:

   ```sh
   git checkout main && git pull
   node tools/release.js --check
   git tag v1.1.0
   git push origin v1.1.0
   ```

   Den GitHub-Release legt dann der Workflow [`.github/workflows/release.yml`](../.github/workflows/release.yml) an, mit den Punkten aus `CHANGELOG.md` und einem Hinweis, wie man aktualisiert. Er heißt wie der Tag, einen eigenen Namen kannst du danach auf GitHub setzen. Legst du den Release lieber selbst auf GitHub an (mit neuem Tag oder zu einem vorhandenen), setzt der Workflow beim Veröffentlichen die Notizen aus `CHANGELOG.md` ein, der Name bleibt. Die Notizen zum Ansehen: `node tools/release.js --print-notes v1.1.0`. Ein paar Minuten nach dem Tag hängt der Workflow Kartendaten die `Kartenscanner.exe` an den Release; fehlt sie, **Actions > Kartendaten > Run workflow** mit dem Tag im Feld „release“.
8. In einer Testtabelle **Pokémon > Updates > Nach Updates suchen** öffnen: Das fragt sofort bei GitHub nach. **Neue Version holen** ausprobieren und die Übernahme einmal durchspielen. Von selbst merkt eine Tabelle eine neue Version spätestens nach 6 Stunden oder beim nächtlichen Preislauf.

## Regeln

- Die Release-Notizen stehen nur in `CHANGELOG.md`. `releases/channel.json` schreibt `tools/release.js`, nie von Hand.
- Einen veröffentlichten Tag nie verschieben. Fehler werden mit einer neuen Version behoben.
- Eine Version nicht aus `channel.json` löschen, solange Tabellen sie installiert haben.
- Die Namen der Blätter, die die Übernahme kopiert (`updTakeoverSheets_` in `src/Update.gs`), bleiben gleich, oder die neue Version stellt alte Namen in `takeoverRun` selbst um. Die Übernahme läuft immer mit dem Code der neuen Tabelle.
- Ein neues Blatt des Tools gehört in `SHEETS` oder `toolSheetNames_` (`src/Code.gs`). Jede Tabelle speichert diese Liste als `TOOL_SHEETS`. Daran erkennt eine spätere Version bei der Übernahme, dass ein gleichnamiges Blatt in einer älteren Tabelle dem Nutzer gehört, und kopiert es als „… (alt)“.
- Die Namen der Auslöser-Funktionen (`naechtlicherPreislauf`, `continuePriceRun`, `beiStrukturAenderung`) bleiben gleich, sonst laufen bestehende Auslöser nach einem Update von Hand ins Leere.
- Die Funktionen der Dashboard-Knöpfe (`fn` in `DASH_BUTTONS`, `src/Code.gs`) bleiben öffentlich und behalten ihren Namen. Jede Tabelle hat den Namen am Bild gespeichert; bis sie nach einem Update ihre Blätter neu aufbaut, ruft der Knopf noch den alten.
- Neue Bilder für die Dashboard-Knöpfe: `NODE_PATH="$(npm root -g)" node tools/dashboard-knoepfe.js` (braucht Playwright mit Chromium; zeichnet den aktiven Look aus `docs/dashboard/looks.json`, ein anderer Look: `docs/dashboard/README.md`), die PNGs in `assets/dashboard/` committen und pushen, `DASH_ASSETS` auf genau diesen Commit stellen und `DASH_ASSET_VERSION` erhöhen. Prüfen, dass `DASH_ASSETS` + `erfassen.png` im Browser ein Bild zeigt. Den Pull Request mit einem Merge-Commit mergen (nicht „Squash“ oder „Rebase“), dann bleibt der Commit für immer in `main`.
- Eine neue Script- oder HTML-Datei in `src` kommt in `HEADER_FILES` (`tools/release.js`) und bekommt mit `--stamp` den Kopf mit der Version. Ein Test meldet Dateien ohne Kopf. Den Kopf von `Import.gs` schreibt das Werkzeug auch in `parts/00_shared.gs`, sonst wäre er nach `sh build_import.sh` weg.
- Neue Rechte (`oauthScopes` in `src/appsscript.json`) nur, wenn nötig: Google fragt jeden Nutzer bei jeder neuen Tabelle danach.
- Alles, was zur Tabelle gehört, steht im Blatt „Tool-Einstellungen“ (`settingGet_`/`settingSet_`), nicht in den Skript-Eigenschaften. Die sind nur für laufende Vorgänge da.

## Die Vorlage

Neue Nutzer kopieren die Vorlage-Tabelle (`templateUrl` in `releases/channel.json`, Form `https://docs.google.com/spreadsheets/d/<ID>/copy`), und **Neue Version holen** kopiert sie für bestehende Nutzer. Für Vorabversionen gibt es eine zweite Vorlage (`--template` beim Release). So entsteht und bleibt eine Vorlage aktuell:

1. Neue, leere Tabelle anlegen, den Code wie unter „Von Hand aktualisieren“ im README einfügen (vor dem Mergen den Code aus `src` des Pull-Request-Branchs, den Tag gibt es dann noch nicht), **Pokémon > Karten erfassen** öffnen. Das richtet die Tabelle ein.
2. Die Vorlage braucht keine Auslöser (sie soll nachts keine Preise holen) und keine Skripteigenschaft `SPREADSHEET_ID` (Kopien bekommen sie beim ersten Öffnen selbst). In der Hauptvorlage löscht **Karten erfassen** ab Version 1.2.3 beides selbst (`TEMPLATE_SHEET_ID` in `src/Code.gs`, #67). In jeder anderen Vorlage (Vorabversion, neue Hauptvorlage, deren ID noch nicht im Code steht) von Hand: in Apps Script unter **Trigger** alle Auslöser löschen und unter **Projekteinstellungen > Skripteigenschaften** `SPREADSHEET_ID` löschen.
3. Keine Karten eintragen. Freigeben: „Jeder mit dem Link“ als Betrachter. In den Freigabe-Einstellungen (Zahnrad) muss „Betrachter und Kommentatoren können die Optionen zum Herunterladen, Drucken und Kopieren sehen“ an sein, sonst kann **Neue Version holen** sie nicht kopieren.
4. Den Link der Vorlage im Kanal eintragen, einmal für die Hauptvorlage: `node tools/release.js --main-template https://docs.google.com/spreadsheets/d/<ID>/copy`. Bei einer neuen Hauptvorlage auch `TEMPLATE_SHEET_ID` in `src/Code.gs` und die Script-ID in `.clasp.json` ändern (ein Test prüft, dass `TEMPLATE_SHEET_ID` zum Kanal passt). Eine Vorlage für Vorabversionen kommt dagegen beim Release mit `--template` an die Version.
5. Bei jeder neuen Version kommt der Code der Hauptvorlage vor dem Mergen über den Job „Vorlage“ (nächster Abschnitt). Ohne ihn den Code von Hand ersetzen (README „Von Hand aktualisieren“, den Code aus `src` des Pull-Request-Branchs). Danach **Pokémon > Karten erfassen** einmal öffnen; in einer Vorlage, deren ID nicht im Code steht, danach Schritt 2 wiederholen. Die Hauptvorlage bekommt nur fertige Versionen, eine Vorabversion kommt in ihre eigene Vorlage.

Eine Kopie erkennt sich am Eintrag `Tabellen-ID` im versteckten Blatt „Tool-Einstellungen“: Steht dort eine andere ID, richtet sie sich beim ersten Öffnen der Seitenleiste ein. Eine Kopie von **Neue Version holen** trägt dazu `TAKE_FROM` (Link der alten Tabelle) und bietet die Übernahme sofort an.

## Code automatisch in die Vorlage

Der Job „Vorlage“ in [`.github/workflows/test.yml`](../.github/workflows/test.yml) startet nach grünen Tests [`tools/vorlage.sh`](../tools/vorlage.sh) (#67). Auf Knopfdruck schreibt das mit [clasp](https://developers.google.com/apps-script/guides/clasp), Googles Werkzeug für Apps Script, alle Dateien aus `src/` in die Vorlage (es ersetzt alle Dateien dort). Danach, und bei jedem anderen Lauf, sieht es nach, welche Version die Vorlage hat:

- **Actions > Tests > Run workflow** mit Haken bei „vorlage“: einspielen, mit dem Code des gewählten Branchs. Danach zeigt der Lauf „Vorlage hat Version …“, sonst ist er rot.
- Jeder andere Lauf (Push, Pull Request, „Run workflow“ ohne Haken): nur nachsehen. Ein Pull Request oder ein Merge spielt nie etwas ein. Der Lauf zeigt als Hinweis, welche Version die Vorlage hat. Auf `main` warnt er, wenn sie nicht zur Version auf `main` passt: dann einspielen und **Karten erfassen** nachholen. Er warnt auch, wenn clasp die Vorlage nicht lesen kann.
- Eine Vorabversion spielt der Job nicht ein, ihre Vorlage bekommt den Code von Hand.

Ist der Apps-Script-Editor der Vorlage gerade offen, ihn vorher neu laden, sonst schreibt er beim Speichern den alten Stand zurück. Von Hand geht dasselbe mit `sh tools/vorlage.sh einspielen` (Node.js ab 20 und eine clasp-Anmeldung auf dem Rechner).

Einmal einrichten:

1. Am besten ein eigenes Google-Konto nur dafür anlegen und die Vorlage mit ihm als Bearbeiter teilen. Die Anmeldung darf alle Skripte ihres Kontos ändern; mit einem eigenen Konto kann sie höchstens die Vorlage ändern, nicht deine Sammlung oder dein Drive. Reichen Bearbeiter-Rechte nicht, das Konto nehmen, dem die Vorlage gehört.
2. Mit diesem Konto (Inkognito-Fenster) <https://script.google.com/home/usersettings> öffnen und **Google Apps Script API** einschalten.
3. Auf einem Rechner mit Node.js ab 20 `npx @google/clasp@3.4.1 login` ausführen, im Browser mit diesem Konto anmelden und zulassen. clasp legt im Benutzerordner die Datei `.clasprc.json` an.
4. Ihren ganzen Inhalt auf GitHub unter **Settings > Secrets and variables > Actions > New repository secret** als `CLASPRC_JSON` speichern. Danach auf dem Rechner `npx @google/clasp@3.4.1 logout`, damit die Anmeldung dort nicht liegen bleibt.
5. Die Script-ID der Vorlage (Vorlage > **Erweiterungen > Apps Script** > Zahnrad **Projekteinstellungen** > **Script-ID**) in `.clasp.json` bei `scriptId` eintragen. Sie ist nicht geheim.

Meldet der Job „401“, „invalid_grant“ oder „kann die Vorlage nicht lesen“, ist die Anmeldung abgelaufen oder der Schalter aus: Schritt 2 prüfen, Schritt 3 und 4 wiederholen. Fehlen Secret oder Script-ID, überspringt sich der Job mit einem Hinweis; dann kommt der Code wie früher von Hand in die Vorlage.

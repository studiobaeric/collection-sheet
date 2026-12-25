# Kartenscanner

Mit dem Kartenscanner fotografierst du deine Ordnerseiten mit dem Handy, und der PC erkennt die Karten darauf (#19, #70). Du prüfst jede Seite am PC und übernimmst sie mit einem Klick in deine Tabelle. Er merkt sich deine Ordner mit allen Seiten: In der Tabelle steht bei jedem Exemplar, in welchem Ordner es steckt.

Der Kartenscanner ist ein Programm für Windows und für Macs mit Apple-Chip (M1 und neuer, #95). Das Handy braucht keine App: Es öffnet eine Seite, die der PC im Heimnetz anbietet. Fotos und Ordnerseiten bleiben auf dem PC, ins Sheet geht nur, welche Karte in welchem Ordner ist.

So erkennt er die Karten:

1. **Karten finden:** OpenCV sucht die Kartenränder im Foto und zieht jede Karte gerade.
2. **Bild vergleichen:** DINOv2 (Meta, Apache 2.0) rechnet die ganze Karte und das Motiv in Zahlenvektoren um. Diese werden mit den Vektoren aller englischen Karten von tcgdex verglichen. Das Motiv ist auf deutschen und englischen Karten gleich, und die tcgdex-IDs gelten für alle Sprachen.
3. **Nummer prüfen:** Die Texterkennung liest die Nummer unten auf der Karte (z. B. „136/189“). Bei Neuauflagen mit gleichem Motiv entscheidet die Nummer. Dafür laufen die PP-OCR-Modelle von PaddleOCR (Apache 2.0) über RapidOCR.

Holo und Reverse Holo erkennt er nicht, die Variante stellst du am PC ein. Gerechnet wird nur auf dem Prozessor.

## Einrichten (einmal)

1. Auf GitHub unter **Releases** bei der neuesten Version (z. B. 1.3.0) unter **Assets** die `Kartenscanner.exe` herunterladen und an einen festen Platz legen, z. B. auf den Desktop. Testversionen von einem Versions-Branch hängen am Vorab-Release **Kartenscanner (Testversion)**, immer unter demselben Link: https://github.com/studiobaeric/collection-sheet/releases/download/kartenscanner-test/Kartenscanner.exe (zusätzlich als Artefakt **Kartenscanner-windows** unter **Actions > Kartendaten**, als ZIP und deutlich langsamer).
2. Die exe per Doppelklick starten. Windows warnt vor einem unbekannten Herausgeber, weil die exe nicht signiert ist: **Weitere Informationen > Trotzdem ausführen**.
   **Mac (Apple-Chip):** Statt der exe `Kartenscanner-mac.zip` laden (Testversion: https://github.com/studiobaeric/collection-sheet/releases/download/kartenscanner-test/Kartenscanner-mac.zip), per Doppelklick entpacken und `Kartenscanner` z. B. in den Ordner Programme legen. Er ist nicht von Apple signiert: Beim ersten Doppelklick meldet macOS, dass er nicht geprüft werden kann. **Fertig** klicken, dann **Systemeinstellungen > Datenschutz & Sicherheit**, ganz unten **Dennoch öffnen** und mit dem Passwort bestätigen. Danach startet er mit Doppelklick im Terminal; das Terminalfenster ist das schwarze Fenster aus Schritt 4. Fragt macOS, ob er eingehende Verbindungen annehmen darf, **Erlauben** klicken. Die Anmeldung bei Google liegt auf dem Mac im Schlüsselbund, Ordner, Seiten, Fotos und Kartendaten unter `~/Library/Application Support/Kartenscanner`.
3. Fragt die Windows-Firewall, ob der Kartenscanner ins Netzwerk darf: **Private Netzwerke** anhaken und **Zugriff zulassen**. Sonst erreicht ihn das Handy nicht.
4. Beim ersten Start lädt er die Kartendaten von GitHub, etwa 410 MB. Danach lädt er nur noch, was sich geändert hat. Im Browser öffnet sich die Seite des Kartenscanners (`http://127.0.0.1:8770`). Das schwarze Fenster bleibt offen, solange du scannst. Schließen beendet den Kartenscanner.
5. **Mit dem Sheet verbinden:** Auf der Seite des Kartenscanners **Mit Google anmelden** klicken. Im Browser meldest du dich mit dem Google-Konto an, dem deine Sammlung gehört (oder mit dem sie geteilt ist), und wählst in Googles Datei-Auswahl deine Tabelle. Der Kartenscanner bekommt nur Zugriff auf diese eine Tabelle, auf nichts sonst in deinem Drive. Die Tabelle braucht Version 1.3.3 oder neuer, und **Pokémon > Karten erfassen** muss dort einmal gelaufen sein (das legt das Blatt **Kartenscanner-Eingang** und die Auslöser an).
6. **Handy verbinden:** Auf der Seite des Kartenscanners **Handy verbinden** öffnen. Das Handy muss im selben WLAN sein wie der PC. Den QR-Code mit der Handy-Kamera scannen. Beim ersten Mal warnt das Handy, die Verbindung sei nicht sicher, weil der PC ein eigenes Zertifikat hat: in Chrome **Erweitert > Weiter zu …**, auf dem iPhone **Details einblenden > diese Website besuchen**. Dann die Kamera erlauben. Startet die Kamera nicht, auf der Handy-Seite einmal das Zertifikat installieren (Anleitung unter **Warnung abschalten**) oder mit **Kamera-App** fotografieren.

## Scannen

Auf dem Handy wählst du, was du fotografierst:

- **Neuen Ordner scannen:** Name, Ort (wo der Ordner steht) und Fächer pro Seite (4, 9 oder 12).
- **Ordner aktualisieren:** einzelne Seiten (der PC erkennt an den Karten, welche Seite es ist) oder der ganze Ordner. Beim ganzen Ordner zeigt das Handy am Ende, welche Seiten noch fehlen.
- **Ordner bearbeiten (am PC, links unter „Ordner“):** alle gespeicherten Seiten mit Foto. „Neu fotografieren“ und „+“ (Seite an dieser Stelle einfügen) schicken das Handy zur Kamera, „Löschen“ merkt eine Seite zum Löschen vor. Beim Prüfen warnt der PC, wenn eine Karte der alten Seite fehlt („Karte entfernt“ oder „Karte auf anderer Seite“) oder eine Karte noch auf einer anderen Seite steht („verschoben?“: „Ja, aus Seite N entfernen“ ändert die andere Seite ohne neues Foto, „Nein“ macht ein weiteres Exemplar, „Seite N anzeigen“ zeigt beide Fotos nebeneinander). Jede Warnung zeigt das Bild der Karte. Ins Sheet geht alles beim Abschluss. Zum Umsortieren ziehst du eine Seite mit der Maus an ihre neue Stelle; das gilt sofort, denn das Sheet kennt nur den Ordnernamen, keine Seiten. Oben wählst du, was unter jeder Seite steht: Pokédex-Nummern (holt die PC-Seite einmal bei tcgdex), Set mit Kartennummern, Namen. **Ordner löschen …** fragt, was mit seinen Karten passiert: „Nicht zugeordnet machen“ (sie bleiben ohne Ordner in der Sammlung) oder „Alle Karten aus dem Sheet löschen“ (erst nach Eintippen des Ordnernamens). Ein offener Scan des Ordners wird mit verworfen, Seiten und Fotos verschwinden vom PC, der Name ist danach wieder frei.
- **Karten ohne Ordner scannen:** einzelne Karten, z. B. aus einer Kiste.

Der Schalter **Vorhandene Karten ohne Ordner zuordnen** (an): Hast du eine Karte schon in der Sammlung, aber ohne Ordner, bekommt dieses Exemplar den Ordner, statt dass ein neues dazukommt. Zustand, Sprache und eigener Preis bleiben.

Halte das Handy ruhig über die Seite. Gelbe Rahmen zeigen die gefundenen Karten. Steht das Bild eine Sekunde still und ist es scharf, löst das Handy von selbst aus. Steht **Unscharf** im Bild, wartet es: ruhig halten oder etwas weiter weg. Ist ein Foto trotzdem unscharf, sagt das Handy es gleich nach dem Auslösen. Dann lieber löschen und noch einmal fotografieren. Am PC steht derselbe Hinweis über der Seite. Unten erscheint jede Seite als kleines Bild. Antippen öffnet sie: neu aufnehmen, löschen oder beim Aktualisieren die Seite im Ordner wählen. Am Ende **Fertig**.

Am PC erscheint jede Seite, sobald sie erkannt ist. Links in der Liste steht jede Seite mit der Zahl ihrer Karten: orange heißt noch nicht geprüft, grün geprüft, rot ein Fehler. Rechts daneben das Foto, die erkannten Karten an ihrem Platz mit Set-Symbol und Nummer (den Set-Namen zeigt das Symbol, wenn du mit der Maus darauf zeigst) und die gewählte Karte: Ausschnitt neben dem Treffer, die gelesene Nummer und andere Treffer (Tasten 1 bis 9). Passt keiner, gibst du im Feld bei der Karte die Nummer ein, wie sie auf der Karte steht (wählt unter den Karten mit gleichem Bild), oder den Namen, gern mit Nummer (sucht wie „Hinzufügen“ in der Tabelle). Die Suchergebnisse stehen nach Ähnlichkeit zum Foto sortiert; bei vielen Treffern zeigt der PC die ähnlichsten 24, **Mehr anzeigen** holt die nächsten (braucht die Tabelle ab 1.3.2). Variante, Zustand und Sprache stellst du je Karte ein, **Weglassen** lässt eine Karte aus. Orange markierte Karten sind unsicher, bitte vergleichen; grün heißt, die gelesene Nummer passt zur gewählten Karte. Mit den Pfeiltasten wechselst du die Karte, **Enter** übernimmt die Seite ins Sheet.

Hat der Scanner eine Karte übersehen oder falsch umrandet, änderst du die Rahmen im Foto: ziehen verschiebt einen Rahmen, die Punkte an den Ecken passen ihn an, auf freier Fläche ziehst du einen neuen auf, **Rechteck löschen** entfernt ihn (z. B. eine Spiegelung). Die Karte im geänderten Rahmen erkennt der Scanner neu. **Nahaufnahme am Handy** und **Seite neu aufnehmen** öffnen am Handy die Kamera dafür, auch wenn es schon fertig war (die Handy-Seite muss dazu offen sein). Hat der Scanner die Karte in der Nahaufnahme falsch umrandet, öffnet der Knopf mit den vier Ecken neben der Kamera die Nahaufnahme: Ecken auf die Karte ziehen, **Neu erkennen**.

Im Raster ziehst du eine Karte in ein anderes Fach. Auf eine andere Karte gezogen, tauschen die beiden die Plätze. Die Fächer ordnen nur die Ansicht, ins Sheet schreibt der Scanner sie nicht.

Beim Aktualisieren gleicht der PC erst beim **Abschluss** den ganzen Ordner ab. Karten, die nicht mehr im Ordner sind, kannst du ohne Ordner behalten (vorgewählt) oder aus der Sammlung entfernen, für alle auf einmal oder je Karte. Hat sich die Sammlung geändert, seit du den Abschluss geöffnet hast, schreibt der PC nichts und bittet, ihn neu zu öffnen.

## Was im Sheet ankommt

- Jedes Exemplar bekommt den Namen seines Ordners in der Spalte **Ordner** im versteckten Blatt Daten. Sammlung und Suche zeigen ihn noch nicht (#73). Seiten und Fächer kennt nur der PC.
- Neue Karten kommen wie beim Hinzufügen in der Seitenleiste dazu: deutsche Daten (sonst englische), Bild, Preis.
- Exemplare werden nur innerhalb desselben Ordners zusammengelegt. Ein Exemplar, das du in der Seitenleiste hinzufügst, hat keinen Ordner.
- Hat sich die Sammlung inzwischen geändert (z. B. am Handy in der Web-App), lehnt das Sheet eine Seite ab, statt etwas Falsches zu schreiben. Dann die Seite am PC noch einmal übernehmen.

## Sicherheit

- Die Seite am PC antwortet nur auf dem PC selbst. Die Handy-Seite braucht den Schlüssel aus dem QR-Code und läuft verschlüsselt (HTTPS) mit einem eigenen Zertifikat, das nur für die Adressen deines PCs gilt.
- Der Kartenscanner hat bei Google nur das Recht `drive.file`: Er sieht und ändert nur die Tabelle, die du in der Datei-Auswahl gewählt hast. Die Anmeldung liegt mit Windows verschlüsselt in `%LOCALAPPDATA%\Kartenscanner\scanner\einstellungen.json` und gilt nur für dein Windows-Konto. **Abmelden** (Klick auf „Sheet: …“ oben) gibt den Zugang bei Google zurück. Entziehen kannst du ihn auch unter [myaccount.google.com/connections](https://myaccount.google.com/connections).
- Der Kartenscanner schreibt nichts direkt in deine Daten. Er legt Anfragen ins versteckte Blatt **Kartenscanner-Eingang**, und das Skript deiner Tabelle bucht sie selbst ein, mit denselben Prüfungen wie die Seitenleiste.

## Nach „Neue Version holen“

Am PC oben auf „Sheet: …“ klicken, **Andere Tabelle wählen** und in der Datei-Auswahl die neue Tabelle wählen. Die alte Tabelle lehnt den Kartenscanner ab und sagt das auch. Deine Ordner und Seiten auf dem PC bleiben.

## Wenn etwas nicht geht

- **Die Handy-Seite lädt nicht:** Handy und PC im selben WLAN? Gast-WLANs trennen die Geräte oft. In Windows das WLAN als privates Netzwerk einstellen und in der Windows-Firewall dem Kartenscanner den Zugriff in privaten Netzwerken erlauben (**Windows-Sicherheit > Firewall- und Netzwerkschutz > Zugriff von Apps durch die Firewall zulassen**).
- **„Wartet aufs Sheet …“:** Das Sheet antwortet sonst in Sekunden. Dauert es immer bis zu 5 Minuten, in der Tabelle einmal **Pokémon > Karten erfassen** öffnen, das richtet die Auslöser ein. Ist der Kartenscanner beendet, bevor die Antwort kam, bucht das Sheet die Seite trotzdem ein; sie wird beim nächsten Senden nicht doppelt gezählt (Kennung der Seite, 6 Stunden).
- **„Diese Tabelle hat kein Blatt Kartenscanner-Eingang“:** Die Tabelle ist älter als 1.3.3, oder **Karten erfassen** lief dort noch nie.
- **„Die Google-Anmeldung gilt nicht mehr“:** oben auf „Sheet: …“ klicken und neu anmelden.
- **„Port … ist belegt“:** Der Kartenscanner läuft schon (schwarzes Fenster suchen).
- Ordner, Seiten und Fotos liegen unter `%LOCALAPPDATA%\Kartenscanner\scanner`, die Kartendaten daneben.

## Trefferquote messen

Den Ordner mit deinen Fotos im Explorer auf die `Kartenscanner.exe` ziehen (nicht ins Fenster). Statt des Scanners startet dann die Messung (#69).

Je Foto nennt sie die gefundenen Karten mit dem besten Treffer. Alles Weitere schreibt sie in `ergebnis.json` im Fotoordner: je Karte den Ausschnitt, den gelesenen Text am unteren Rand und die zehn besten Treffer, je Foto die Dauer, aufgeteilt in Bildvergleich, Nummer lesen und Rest. Die Fotos werden dafür wie später am Handy auf 3000 Pixel verkleinert.

Die Kartendaten liegen unter `%LOCALAPPDATA%\Kartenscanner`. Fotos verlassen den PC nicht.

## Woher die Kartendaten kommen

Der Workflow [kartendaten.yml](../.github/workflows/kartendaten.yml) legt sie in den Release **kartendaten** (eine Vorabversion, die nie als neueste Version erscheint):

- `dinov2-base.onnx`: DINOv2 von Hugging Face, einmal mit `scanner.export_model` nach ONNX gewandelt. Der Kartenscanner braucht dadurch kein torch.
- `index.npz`: die Vektoren aller englischen tcgdex-Karten mit Bild, ohne TCG Pocket. Karten ohne Bild bei tcgdex fehlen (#64).
- `kartendaten.json`: Prüfsummen, Zahl der Karten und Stand. Die exe prüft jede Datei, bevor sie sie benutzt.

Der Workflow läuft bei Änderungen an `server/` auf einem Versions-Branch, von Hand und einmal pro Woche (das erst, wenn er auf main liegt). Jeder Lauf ergänzt nur neue Karten. Der erste Lauf rechnet alle rund 20.000 Karten durch. Schafft er das nicht in 290 Minuten, macht der nächste Lauf weiter, und `kartendaten.json` sagt bis dahin `"complete": false`. Danach baut der Workflow die exe und prüft sie mit einer echten Karte.

Den Index von vorn bauen: im Release `index.npz` löschen. Ein neues Modell: dort `dinov2-base.onnx` löschen, dann baut der nächste Lauf beides neu.

## Entwickeln

Die festgelegten Pakete brauchen Python 3.12. Die Tests laufen ohne Modell und ohne Netz: Statt DINOv2 nehmen sie ein einfaches Bild-Embedding, die Texterkennung ist echt. Ist torch installiert, testen sie auch die ONNX-Ausfuhr mit Zufallsgewichten.

```sh
cd collection-sheet/server
uv venv --python 3.12 && source .venv/bin/activate
uv pip install -r requirements.txt pytest pillow
python -m pytest tests
```

Die Handy-Seite (`static/handy.html`) prüft `NODE_PATH="$(npm root -g)" node tools/handy-strom.js` im Repo-Ordner: Livebild, Foto, Malmodus und Pause in Chromium mit künstlicher Kamera (braucht Playwright).

Ohne exe starten: `python -m scanner.app` (Kartenscanner) oder `python -m scanner.measure ~/Bilder/Testfotos` (Messung). Die Kartendaten landen dabei unter `~/.local/share/kartenscanner` (oder in `DATA_DIR`).

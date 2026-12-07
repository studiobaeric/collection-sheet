# Kartenscanner

Der Kartenscanner erkennt Pokémon-Karten auf Fotos von Ordnerseiten (bis zu 9 Karten, #19). Er läuft als Programm auf einem Windows-PC. Später fotografierst du mit dem Handy über eine Seite, die der PC im Heimnetz anbietet, und fügst die erkannten Karten von dort aus deiner Tabelle hinzu (#70). Im Moment misst er nur, wie gut er trifft (#69).

So erkennt er die Karten:

1. **Karten finden:** OpenCV sucht die Kartenränder im Foto und zieht jede Karte gerade.
2. **Bild vergleichen:** DINOv2 (Meta, Apache 2.0) rechnet die ganze Karte und das Motiv in Zahlenvektoren um. Diese werden mit den Vektoren aller englischen Karten von tcgdex verglichen. Das Motiv ist auf deutschen und englischen Karten gleich, und die tcgdex-IDs gelten für alle Sprachen.
3. **Nummer prüfen:** Die Texterkennung liest die Nummer unten auf der Karte (z. B. „136/189“). Bei Neuauflagen mit gleichem Motiv entscheidet die Nummer. Dafür laufen die PP-OCR-Modelle von PaddleOCR (Apache 2.0) über RapidOCR.

Holo und Reverse Holo erkennt er nicht. Gerechnet wird nur auf dem Prozessor.

## Trefferquote messen

1. Auf GitHub unter **Actions > Kartendaten** den neuesten grünen Lauf öffnen und unten das Artefakt **Kartenscanner-windows** herunterladen. Darin steckt `Kartenscanner.exe`.
2. Die exe per Doppelklick starten. Windows warnt vor einem unbekannten Herausgeber, weil die exe nicht signiert ist: **Weitere Informationen > Trotzdem ausführen**.
3. Beim ersten Start lädt sie die Kartendaten von GitHub, etwa 410 MB. Danach lädt sie nur noch, was sich geändert hat.
4. Den Ordner mit deinen Fotos in das Fenster ziehen und Enter drücken.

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

Ohne exe messen: `python -m scanner.measure ~/Bilder/Testfotos`. Die Kartendaten landen dabei unter `~/.local/share/kartenscanner` (oder in `DATA_DIR`).

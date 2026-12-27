# Changelog

Was sich in jeder Version des Tools geändert hat, neueste zuerst. Daraus entstehen die Release-Notizen: `node tools/release.js` schreibt die Punkte nach `releases/channel.json`, die Tabellen zeigen sie unter **Updates**. Beim Push eines Tags `v…` legt GitHub den Release mit denselben Punkten an.

Eine neue Version eintragen (Ablauf in [docs/RELEASE.md](docs/RELEASE.md)):

- Oben einen Abschnitt `## [1.2.0]` anlegen, ohne Datum. Das Datum trägt `tools/release.js` beim Release ein.
- Je Neuerung ein kurzer Stichpunkt (höchstens 70 Zeichen, kein ganzer Satz), aus Sicht der Nutzer, als einfacher Text ohne Markdown (die Tabellen zeigen ihn so, wie er hier steht) und ohne Punkt am Ende. Details gehören in die Anleitung, nicht hierher.

## [1.3.6] – 2026-12-27

- Preis ist der 30-Tage-Schnitt von Cardmarket statt des Trends
- Preisänderung 7/30/90 Tage: erst nach so vielen Tagen vergleichbar
- Kamera am Handy nach dem Foto sofort frei, Foto klein in der Ecke

## [1.3.5] – 2026-12-25

- Kartenscanner hängt nicht mehr nach der Wahl einer anderen Tabelle
- Paldea-Tauros: Rasse am Kartentyp erkannt (Feuer, Wasser)
- Ordner in der Seitenleiste des Kartenscanners einklappbar
- Kartenscanner findet Karten in Toploadern (vorher oft nur eine)
- Gezogene Ecken bleiben am PC sofort, wo du sie loslässt
- Ordneransicht am PC: Seiten neu fotografieren, einfügen, löschen
- Warnung bei fehlenden oder verschobenen Karten im Ordner
- Kartenscanner auch für Macs mit Apple-Chip
- Ordner im Kartenscanner löschen, Karten behalten oder mit entfernen
- Seiten in der Ordneransicht per Ziehen umsortieren
- Infos unter den Seiten: Pokédex-Nummern, Set, Namen
- Grüner Rahmen, wenn die gelesene Nummer zur Karte passt

## [1.3.4] – 2026-12-10

- Handy-Scanseite braucht deutlich weniger Strom
- Kamera am Handy pausiert nach 2 Minuten ohne Bewegung
- „Kein Kamerabild?“ am Handy schaltet auf Ersatzanzeige und zurück
- Neue Tabelle aus „Neue Version holen“ ist schneller eingerichtet
- Übernahme baut die Sammlung nicht mehr neu auf
- Nach „Neue Version holen“ nur noch Link und kurze Schritte
- Kartenscanner bucht Seiten schneller ins Sheet
- Kartenscanner-Anfragen kosten im Sheet weniger Skriptzeit
- Variante Cosmic Holo im Kartenscanner und in der Seitenleiste
- Paldea-Tauros und Galar-Flampivian zählen zur Regionalform

## [1.3.3] – 2026-12-09

- Kartenscanner meldet sich mit Google an, ohne Bereitstellung
- Sammlung im Kartenscanner per Google-Dateiauswahl wählen
- Kartenscanner hat nur Zugriff auf die gewählte Tabelle
- Sheet bucht Kartenscanner-Seiten selbst ein
- Menüpunkt Kartenscanner verbinden und Verbindungscode entfernt

## [1.3.2] – 2026-12-09

- Suche am PC zeigt auch bei vielen Treffern die ähnlichsten Karten
- Mehr anzeigen holt am PC die nächsten Suchergebnisse
- Ecken einer Nahaufnahme am PC nachträglich anpassen
- Nahaufnahme hängt nach einem Neustart nicht mehr fest
- Ordner-Abschluss stoppt, wenn sich die Sammlung inzwischen änderte
- Kartenscanner weist Anfragen ohne Schlüssel sofort ab
- Funktion apiPruefen und Blatt API-Check entfernt
- Ungenutzten Code aufgeräumt

## [1.3.1] – 2026-12-08

- Suche am PC zeigt die Ähnlichkeit zum Foto und sortiert danach
- Doppelt fotografierte Seiten werden markiert und lassen sich klären
- Handy nimmt die Hauptkamera statt Weitwinkel, Knopf zum Wechseln
- Kartenansicht am PC kompakter: zwei Reihen Treffer, Suche darüber
- Kartenansicht passt auch auf schmalere Bildschirme
- Rechtecke mit Entf oder Rücktaste löschen
- Seite neu aufnehmen und verwerfen per Knopf im Seitenfoto
- Kartenscanner.exe hängt von selbst am GitHub-Release

## [1.3.0] – 2026-12-08

- Kartenscanner am PC: Handy fotografiert, PC erkennt die Karten
- Handykamera erkennt die Ordnerseite und löst von selbst aus
- Handy wartet auf ein scharfes Bild und meldet unscharfe Fotos
- Ordner anlegen, aktualisieren oder Karten ohne Ordner scannen
- Karten ohne Ordner aus der Sammlung bekommen auf Wunsch den Ordner
- Am PC jede Seite prüfen, dann ins Sheet übernehmen
- Am PC Rechtecke verschieben, anpassen, neu ziehen oder löschen
- Am PC Karten im Raster verschieben und tauschen
- Ordner je Exemplar in der neuen Spalte Ordner im Blatt Daten
- Menü Pokémon > Kartenscanner verbinden zeigt den Verbindungscode
- Kartenscanner.exe für Windows, Anleitung im Ordner server
- Google fragt einmal neu nach Rechten: wer die Handy-Seite öffnet

## [1.2.3] – 2026-11-04

- Set-Symbole erscheinen jetzt wirklich statt des Set-Namens
- Übernahme zeigt Schritt für Schritt, wie weit sie ist
- Übernahme behält die Nummern der Pokédex-Formen
- Alte Tabelle heißt nach der Übernahme z. B. „Sammlung (alt 1.2.2)“
- Pokédex: alle Nummern rechtsbündig, auch Formen wie 3.1
- Pokédex-Tab zeigt die Karten eines Pokémon sofort, ohne Laden
- Preislauf schneller: Preise werden seltener ins Blatt geschrieben
- Tabellen vor Version 1.0 lassen sich nur noch über den Import einlesen
- Menüpunkt „API prüfen“ entfernt
- Hinzufügen verliert bei einem Speicherfehler keine Karte mehr
- Nach einem Fehler bei −1 oder Bearbeiten lädt die Sammlung neu
- Suche mit englischem Namen oder Tippfehler schneller

## [1.2.2] – 2026-10-29

- Set-Symbole: neuer Ladeversuch als .png (wirkt erst ab 1.2.3)
- Bearbeiten: Variante änderbar, z. B. Reverse Holo, mit passendem Preis
- Pokédex auf Wunsch mit Formen: Mega, Regional, Gigadynamax und mehr
- Formen je Gruppe per Haken an, im Blatt Pokédex und im Pokédex-Tab
- Karten landen von selbst bei ihrer Form, z. B. Mega-Glurak X
- Bearbeiten: Feld Form, falls eine Karte bei der falschen Form steht
- Formenliste kommt aus PokeAPI und lädt sich wöchentlich neu

## [1.2.1] – 2026-10-29

- Set-Symbol statt Set-Name in Treffern, Sammlung und Bestätigung
- Promo-Sets zeigen einen einheitlichen Stern
- Setfeld mit Auswahlliste aus Symbol und Name
- Nummer geht auch im Namensfeld, z. B. „Pikachu 12“
- Nach dem Hinzufügen: Treffer und Name bleiben, Nummer und Set leer
- Feld Anzahl entfernt, jedes Hinzufügen ist ein Exemplar
- Englische Ersatzdaten als graue Zeile zum Aufklappen
- Sammlung: schlanke Zeile mit Symbol, Nummer und Anzahl
- Aufgeklappt: Karteninfo als Tabelle, Preis mit Veränderung
- „+ Exemplar“ statt +1, mit eigener Sprache und eigenem Zustand
- −1 nur noch am einzelnen Exemplar
- Eigener Preis hinter einem Link in der Karteninfo
- Bilder in der Sammlung klein, mittel oder groß
- Größerer Pfeil, die ganze Zeile klappt auf

## [1.2.0] – 2026-10-29

- Sammlung, Pokédex und Dashboard rechnen selbst, ohne Einsortieren
- Änderungen stehen sofort überall, die roten Hinweise sind weg
- Hinzufügen, +1 und Ändern speichern deutlich schneller
- Kartensuche fragt tcgdex direkt aus dem Browser und ist schneller
- Antippen eines Treffers öffnet die Karte sofort, mit Preis
- Suche nach „Glurak ex“ oder englischen Karten braucht weniger Abrufe
- Unter Apps Script > Ausführungen steht, wie lange jeder Schritt dauert

## [1.1.3] – 2026-10-28

- Nächste Suche wartet nicht mehr auf das Speichern der vorigen Karte
- Hinzufügen und Ändern speichern erst nur ins Blatt Daten
- Knopf „Einsortieren“ aktualisiert Sammlung, Pokédex und Dashboard
- Roter Hinweis, solange Änderungen noch nicht einsortiert sind
- Einsortieren auch im Menü, im Dashboard und nachts von selbst
- Suche merkt sich Sets und Trefferlisten, Wiederholen geht schneller
- Suche im Blatt Sammlung rechnet schneller, auch bei großen Sammlungen
- Suchen im Blatt startet kein Skript mehr, die Zeilen springen nicht
- Mit Bildern sind alle Zeilen der Sammlung gleich hoch
- Hinzufügen mit Bildern wartet nicht mehr auf die Zeilenhöhen
- Tab Sammlung lädt schon beim Öffnen, danach ohne Warten
- Import-Tab öffnen lädt die Sammlung nicht mehr neu
- Knopf „Nochmal +1“ nach dem Hinzufügen entfernt

## [1.1.2] – 2026-10-27

- Hinzufügen: leeres Formular sofort, Karte speichert im Hintergrund
- Zuletzt hinzugefügte Karte steht unter dem Formular
- Antippen zeigt die neue Karte oben in der Sammlung
- Fehler beim Speichern: zwei neue Versuche, dann „Nochmal versuchen“
- Keine doppelten Karten, wenn ein Speichern wiederholt wird
- Warnung, wenn die Script-Dateien nicht dieselbe Version haben
- Fehlt eine Script-Datei, nennt das Tool sie gleich beim Start
- Treffer antippen geht schneller, die Karte ist schon geladen
- Handy-Seite lädt schneller, ohne das Import-Werkzeug

## [1.1.1] – 2026-10-25

- Prüfliste: offene Zeilen sind als freie Karte vorausgewählt
- Prüfliste: Leiste oben mit „Weiter zur Vorschau“
- Vorschau: zeigt, wie viele Zeilen als freie Karte kommen
- Nach Einrichtung und Update öffnet das Dashboard, nicht die Sammlung
- Laufanzeige unten rechts, bis Einrichtung oder Update fertig ist
- Seitenleiste und Handy-Seite: keine Preiskurve und kein 7/30/90 mehr
- Preisänderung in der Sammlung fest über 30 Tage
- Sammlung zeigt alle Karten, Suchen und Sortieren ohne Warten
- Änderungen speichern im Hintergrund, Karte bleibt an ihrer Stelle
- „Neu laden“ holt Änderungen aus dem Blatt oder vom Handy
- Hinzufügen, +1/−1 und Bearbeiten speichern schneller

## [1.1.0] – 2026-10-23

- Neues Blatt „Dashboard“ mit Gesamtwert, Pokédex-Fortschritt und Wertverlauf
- Dashboard-Knöpfe für alle Menüpunkte (nur am Computer)
- Neuer Menüpunkt „Pokémon > Dashboard“
- Version oben in jeder Script- und HTML-Datei
- Suche nach Künstler, z. B. „Arita“
- Preisverlauf pro Karte: Veränderung über 7, 30 oder 90 Tage
- Preiskurve pro Karte in Seitenleiste und Handy-Seite
- Preisverlauf auch für Karten mit eigenem Preis

## [1.0.3] – 2026-10-22

- Neue Tabelle heißt nach der Version in der Vorlage
- Keine Kopie, wenn die Vorlage noch nicht auf der neuen Version ist
- Erklärung zur gelben Google-Leiste „Daten externer Nutzer“
- Menüpunkt „Einrichtung“ entfernt, „Karten erfassen“ richtet alles ein

## [1.0.2] – 2026-10-22

- „Neue Version holen“ legt nur noch eine Tabelle pro Version an
- Gelöschte neue Tabelle lässt sich wieder anlegen

## [1.0.1] – 2026-10-22

- Import: kein Speicherfehler mehr bei Tabs mit vielen leeren Zeilen
- Tab-Auswahl im Import zeigt die echte Zeilenzahl

## [1.0.0] – 2026-10-21

- Hinweis auf neue Versionen, „Neue Version holen“ kopiert die Vorlage
- Übernahme der alten Tabelle mit einem Klick
- Vorabversionen für Freiwillige (Schalter im Bereich Updates)
- Einstellungen stehen jetzt im versteckten Blatt „Tool-Einstellungen“

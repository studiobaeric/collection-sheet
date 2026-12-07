"""Fotos aus einem Ordner ohne Handy und ohne Tabelle durch die Erkennung schicken, um die Trefferquote zu messen (#69).

    Kartenscanner.exe [FOTO-ORDNER [ergebnis.json]]
    python -m scanner.measure [FOTO-ORDNER [ergebnis.json]]

Holt zuerst die Kartendaten von GitHub (scanner.daten). Ohne Ordner fragt er danach. Zeigt je Karte den besten Treffer
und schreibt alles in die Ergebnisdatei (Standard: ergebnis.json im Fotoordner): je Karte den Ausschnitt, den gelesenen
Text am unteren Rand und die zehn besten Treffer, je Foto die Dauer (auch je Schritt).
"""
import json
import os
import sys
import time

import cv2
import numpy as np

from . import build_index, daten, vision

VERSION = '1.3.0'

MAX_PX = 3000   # wie SCAN_MAX_PX in src/Ui.html
TOP = 10        # die App zeigt 3; so sieht die Auswertung, wie knapp die richtige Karte verfehlt wurde


def app_photo(img):
    """Foto so verkleinern und packen wie die App vor dem Senden (lange Seite 3000 Pixel, JPEG 85)"""
    k = min(1, MAX_PX / max(img.shape[:2]))
    if k < 1:
        img = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    return cv2.imdecode(cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, 85])[1], cv2.IMREAD_COLOR)


class Stopwatch:
    """Schritt der Erkennung (Bildvergleich, Nummer lesen), der seine Sekunden mitzählt"""

    def __init__(self, step):
        self.step, self.secs = step, 0.0

    def __call__(self, *args):
        t = time.perf_counter()
        try:
            return self.step(*args)
        finally:
            self.secs += time.perf_counter() - t


def measure(folder, index, embed, read_number, say=print):
    """Alle Fotos im Ordner, nach Namen sortiert -> [{photo, seconds, steps, cards}]"""
    embed, read_number = Stopwatch(embed), Stopwatch(read_number)
    out = []
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        # np.fromfile statt cv2.imread: OpenCV liest unter Windows keine Pfade mit Umlauten
        img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR) if os.path.isfile(path) else None
        if img is None:
            say('%s: kein lesbares Foto, übersprungen' % name)
            continue
        img = app_photo(img)
        t0, e0, n0 = time.perf_counter(), embed.secs, read_number.secs
        cards = vision.scan(img, index, embed, read_number, top=TOP)
        secs = time.perf_counter() - t0
        model, number = embed.secs - e0, read_number.secs - n0  # Rest: Karten finden, ausschneiden, Index durchsuchen
        say('%s: %d Karten in %.1f s (Bildvergleich %.1f s, Nummer %.1f s, Rest %.1f s)'
            % (name, len(cards), secs, model, number, secs - model - number))
        for n, c in enumerate(cards, 1):
            best = c['candidates'][0]
            say('  %d. %s, %s %s (%s), Ähnlichkeit %.2f%s' % (n, best['name'], best['setName'], best['localId'],
                best['id'], best['score'], ', Nummer passt' if best['numberMatch'] else ''))
        out.append({'photo': name, 'seconds': round(secs, 1), 'cards': cards,
                    'steps': {'bildvergleich': round(model, 1), 'nummer': round(number, 1),
                              'rest': round(secs - model - number, 1)}})
    return out


def ask_folder():
    """Ordner erfragen; ins Fenster gezogene Ordner kommen in Anführungszeichen"""
    while True:
        folder = input('\nOrdner mit den Fotos hier hineinziehen (oder den Pfad eingeben) und Enter drücken:\n> ')
        folder = folder.strip().strip('"').strip("'").strip()
        if os.path.isdir(folder):
            return folder
        print('Ordner nicht gefunden: %s' % folder)


def main(argv):
    asked = not argv  # per Doppelklick gestartet: Fenster am Ende offen lassen
    code = run(argv)
    if asked:
        input('\nEnter drücken zum Schließen.')
    return code


def run(argv):
    print('Kartenscanner %s: Trefferquote messen' % VERSION)
    if argv and not os.path.isdir(argv[0]):
        print('Ordner nicht gefunden: %s' % argv[0])
        return 2
    try:
        info = daten.ensure(build_index.DATA)
    except daten.Missing as e:
        print('%s\nBitte mit Internet noch einmal starten.' % e)
        return 1
    if not info.get('complete', True):
        print('Hinweis: Die Vergleichsdatenbank ist noch nicht fertig gebaut (%d Karten).' % info.get('cards', 0))
    index = build_index.load(build_index.INDEX)
    folder = argv[0] if argv else ask_folder()
    print('Lade die Erkennung …')
    embed = vision.Dino(os.path.join(build_index.DATA, daten.MODEL))
    photos = measure(folder, index, embed, vision.NumberReader())
    path = argv[1] if len(argv) > 1 else os.path.join(folder, 'ergebnis.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump({'version': VERSION, 'data': info.get('updated'), 'index': len(index['meta']), 'photos': photos},
                  f, ensure_ascii=False)
    print('\n%d Fotos, %d Karten. Ergebnis: %s'
          % (len(photos), sum(len(p['cards']) for p in photos), os.path.abspath(path)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

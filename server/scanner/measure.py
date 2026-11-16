"""Fotos aus einem Ordner ohne Server und ohne Tabelle durch die Erkennung schicken, um die Trefferquote zu messen.

    python -m scanner.measure FOTO-ORDNER [ergebnis.json]

Braucht den fertigen Index (python -m scanner.build_index). Zeigt je Karte den besten Treffer und schreibt alles in die
Ergebnisdatei: je Karte den Ausschnitt, den gelesenen Text am unteren Rand und die zehn besten Treffer, je Foto die Dauer.
"""
import json
import os
import sys
import time

import cv2

from . import build_index, vision

MAX_PX = 3000   # wie SCAN_MAX_PX in src/Ui.html
TOP = 10        # die App zeigt 3; so sieht die Auswertung, wie knapp die richtige Karte verfehlt wurde


def app_photo(img):
    """Foto so verkleinern und packen wie die App vor dem Senden (lange Seite 3000 Pixel, JPEG 85)"""
    k = min(1, MAX_PX / max(img.shape[:2]))
    if k < 1:
        img = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    return cv2.imdecode(cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, 85])[1], cv2.IMREAD_COLOR)


def measure(folder, index, embed, read_number, say=print):
    """Alle Fotos im Ordner, nach Namen sortiert -> [{photo, seconds, cards}]"""
    out = []
    for name in sorted(os.listdir(folder)):
        img = cv2.imread(os.path.join(folder, name))
        if img is None:
            say('%s: kein lesbares Foto, übersprungen' % name)
            continue
        img = app_photo(img)
        t0 = time.time()
        cards = vision.scan(img, index, embed, read_number, top=TOP)
        secs = round(time.time() - t0, 1)
        say('%s: %d Karten in %.1f s' % (name, len(cards), secs))
        for n, c in enumerate(cards, 1):
            best = c['candidates'][0]
            say('  %d. %s, %s %s (%s), Ähnlichkeit %.2f%s' % (n, best['name'], best['setName'], best['localId'],
                best['id'], best['score'], ', Nummer passt' if best['numberMatch'] else ''))
        out.append({'photo': name, 'seconds': secs, 'cards': cards})
    return out


def main(argv):
    if not argv or not os.path.isdir(argv[0]):
        print(__doc__ if not argv else 'Ordner nicht gefunden: %s' % argv[0])
        return 2
    index = build_index.load(build_index.INDEX)
    if not index or not index['meta']:
        print('Kein Index in %s. Erst bauen: python -m scanner.build_index' % build_index.INDEX)
        return 1
    model = os.environ.get('MODEL', 'facebook/dinov2-base')
    photos = measure(argv[0], index, vision.Dino(model), vision.NumberReader())
    path = argv[1] if len(argv) > 1 else 'ergebnis.json'
    with open(path, 'w', encoding='utf-8') as f:
        json.dump({'model': model, 'index': len(index['meta']), 'photos': photos}, f, ensure_ascii=False)
    print('%d Fotos, %d Karten. Ergebnis: %s'
          % (len(photos), sum(len(p['cards']) for p in photos), os.path.abspath(path)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

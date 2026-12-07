"""Vergleichsdatenbank (Index) aus allen englischen Karten von tcgdex bauen oder um neue Karten ergänzen.

    python -m scanner.build_index [--minuten N]

Läuft auf GitHub (Workflow kartendaten.yml) mit dem Bildmodell aus scanner.export_model im selben Ordner (DATA_DIR).
Nach N Minuten hört er auf, speichert und der nächste Lauf macht dort weiter (GitHub bricht einen Lauf nach 6 h ab).
Danach schreibt er die Beschreibung kartendaten.json für den Kartenscanner.

Das Motiv ist auf deutschen und englischen Karten gleich und die tcgdex-IDs gelten für alle Sprachen, deshalb reicht
der englische Katalog. Die Kartenbilder werden nur zum Rechnen geladen, gespeichert werden nur die Vektoren.
"""
import json
import logging
import os
import re
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np
import requests

from . import daten, vision

API = 'https://api.tcgdex.net/v2/en/'
DATA = daten.DATA
INDEX = os.path.join(DATA, daten.INDEX)
POCKET_SET = re.compile(r'^(?:[AB]\d+[a-z]?|P-[A-Z])$')  # TCG Pocket (digital), wie POCKET_SET_RE in Code.gs
log = logging.getLogger('index')


def _get(url, tries=5, wait=15):
    """GET -> (Antwort, '') oder (None, Grund). Störungen (keine Antwort, 429, 5xx) wartet er bis etwa 4 Minuten ab: Beim
    ersten Lauf fielen sonst über 1.000 Bilder blockweise aus, und ein 503 für ein einziges Set brach den Lauf ab."""
    why = ''
    for n in range(tries):
        if n:
            time.sleep(wait * 2 ** (n - 1))
        try:
            r = requests.get(url, timeout=60)
        except requests.RequestException as e:
            why = type(e).__name__
            continue
        if r.status_code == 200:
            return r, ''
        why = 'HTTP %d' % r.status_code
        if r.status_code != 429 and r.status_code < 500:
            break  # z. B. 404: bleibt so
    return None, why


def get_json(url):
    r, why = _get(url)
    if r is None:
        raise RuntimeError('tcgdex antwortet nicht (%s): %s' % (why, url))
    return r.json()


def get_image(url):
    """Kartenbild -> BGR oder None"""
    r, why = _get(url)
    if r is None:
        log.warning('Bild nicht geladen (%s): %s', why, url)
        return None
    return cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR)


def load(path=INDEX):
    """-> {'vectors': (N, D) float32, 'meta': [..]} oder None"""
    if not os.path.exists(path):
        return None
    with np.load(path, allow_pickle=False) as z:
        return {'vectors': z['vectors'].astype(np.float32), 'meta': json.loads(str(z['meta']))}


def save(index, path=INDEX):
    tmp = path + '.tmp.npz'
    np.savez(tmp, vectors=index['vectors'].astype(np.float16), meta=np.array(json.dumps(index['meta'])))
    os.replace(tmp, path)  # nie eine halbe Datei, auch nicht bei einem Abbruch


def catalog(get=get_json):
    """Alle Karten mit Bild -> [{id, localId, name, setId, setName, official, image}]"""
    out, no_image = [], Counter()
    for s in get(API + 'sets'):
        if POCKET_SET.match(s['id']):
            continue
        full = get(API + 'sets/' + s['id'])
        official = (full.get('cardCount') or {}).get('official')
        for c in full.get('cards') or []:
            if c.get('image'):  # shortcut: Karten ohne Bild bei tcgdex fehlen (Lücken aus pokemontcg.io füllen: #64)
                out.append({'id': c['id'], 'localId': str(c.get('localId', '')), 'name': c.get('name', ''),
                            'setId': s['id'], 'setName': full.get('name', s.get('name', '')),
                            'official': official, 'image': c['image']})
            else:
                no_image[s['id']] += 1
    if no_image:
        log.info('%d Karten ohne Bild bei tcgdex (#64): %s', sum(no_image.values()),
                 ', '.join('%s %d' % kv for kv in no_image.items()))
    return out


def update(embed, get=get_json, fetch=get_image, path=INDEX, batch=32, deadline=None):
    """Fehlende Karten nachtragen, höchstens bis deadline (time.time()) -> (neue Karten, noch fehlende)"""
    old = load(path) or {'vectors': np.zeros((0, 0), np.float32), 'meta': []}
    have = {m['id'] for m in old['meta']}
    todo = [c for c in catalog(get) if c['id'] not in have]
    log.info('%d Karten im Index, %d neu', len(have), len(todo))
    vecs, meta, added, done, failed = [old['vectors']], list(old['meta']), 0, 0, 0
    with ThreadPoolExecutor(8) as pool:
        for n, i in enumerate(range(0, len(todo), batch)):
            if deadline and time.time() > deadline:
                log.info('Zeit um, der nächste Lauf macht weiter')
                break
            part = todo[i:i + batch]
            imgs = list(pool.map(lambda c: fetch(c['image'] + '/low.jpg'), part))
            ok = [(c, im) for c, im in zip(part, imgs) if im is not None]
            failed += len(part) - len(ok)
            if ok:
                cards = [cv2.resize(im, (vision.WARP_W, vision.WARP_H), interpolation=cv2.INTER_AREA) for _, im in ok]
                vecs.append(vision.vectors(embed, cards))
                meta += [c for c, _ in ok]
                added += len(ok)
            done = min(i + batch, len(todo))
            if added and (n % 20 == 19 or done == len(todo)):  # Zwischenstand: ein Abbruch verliert höchstens 20 Runden
                save({'vectors': np.vstack([v for v in vecs if v.size]), 'meta': meta}, path)
                log.info('%d von %d neuen Karten', done, len(todo))
    if added and done < len(todo):
        save({'vectors': np.vstack([v for v in vecs if v.size]), 'meta': meta}, path)
    if failed:
        log.warning('%d Bilder nicht geladen, der nächste Lauf versucht sie wieder', failed)
    return added, len(todo) - done


def main(argv):
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(name)s %(message)s')
    minutes = float(argv[argv.index('--minuten') + 1]) if '--minuten' in argv else None
    added, left = update(vision.Dino(os.path.join(DATA, daten.MODEL)),
                         deadline=time.time() + 60 * minutes if minutes else None)
    cards = len(load(INDEX)['meta'])
    daten.write_manifest(DATA, cards, complete=left == 0)
    log.info('%d Karten neu, %d im Index, %d fehlen noch', added, cards, left)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

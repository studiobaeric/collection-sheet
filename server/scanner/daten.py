"""Kartendaten: das Bildmodell (dinov2-base.onnx) und die Vergleichsdatenbank (index.npz).

GitHub baut beide (Workflow kartendaten.yml, einmal pro Woche) und legt sie mit einer Beschreibung (kartendaten.json:
Prüfsummen, Zahl der Karten, Stand) in den Release „kartendaten“. Der Kartenscanner holt beim Start, was sich geändert
hat, und prüft die Prüfsumme, bevor er eine Datei ersetzt.
"""
import datetime
import hashlib
import json
import os
import sys

import requests

URL = os.environ.get('KARTENDATEN_URL', 'https://github.com/studiobaeric/collection-sheet/releases/download/kartendaten/')
MANIFEST = 'kartendaten.json'
MODEL = 'dinov2-base.onnx'
INDEX = 'index.npz'
FILES = (MODEL, INDEX)


def default_dir():
    """DATA_DIR, sonst unter Windows %LOCALAPPDATA%\\Kartenscanner, auf dem Mac ~/Library/Application Support/Kartenscanner,
    sonst ~/.local/share/kartenscanner"""
    if os.environ.get('DATA_DIR'):
        return os.environ['DATA_DIR']
    if os.environ.get('LOCALAPPDATA'):
        return os.path.join(os.environ['LOCALAPPDATA'], 'Kartenscanner')
    if sys.platform == 'darwin':
        return os.path.join(os.path.expanduser('~'), 'Library', 'Application Support', 'Kartenscanner')
    return os.path.join(os.path.expanduser('~'), '.local', 'share', 'kartenscanner')


DATA = default_dir()


class Missing(Exception):
    """Keine Kartendaten da und keine zu bekommen"""


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def write_manifest(folder, cards, complete):
    """Beschreibung der Dateien im Ordner schreiben (auf GitHub nach dem Bau) -> dict"""
    info = {'files': {n: {'sha256': sha256(os.path.join(folder, n)), 'bytes': os.path.getsize(os.path.join(folder, n))}
                      for n in FILES},
            'cards': cards, 'complete': complete,
            'updated': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}
    with open(os.path.join(folder, MANIFEST), 'w', encoding='utf-8') as f:
        json.dump(info, f, indent=1)
    return info


def read_manifest(folder):
    try:
        with open(os.path.join(folder, MANIFEST), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _have(folder, info, name):
    """Liegt die Datei aus der Beschreibung schon so im Ordner?"""
    mine = (read_manifest(folder) or {}).get('files', {}).get(name)
    path = os.path.join(folder, name)
    return mine == info['files'][name] and os.path.exists(path) and os.path.getsize(path) == mine['bytes']


def _download(name, want, folder, get, say):
    """Datei als NAME.part laden und prüfen -> Pfad der .part-Datei"""
    part = os.path.join(folder, name + '.part')
    r = get(URL + name, stream=True, timeout=60)
    r.raise_for_status()
    done, shown, h = 0, -1, hashlib.sha256()
    with open(part, 'wb') as f:
        for block in r.iter_content(1 << 20):
            f.write(block)
            h.update(block)
            done += len(block)
            pct = 100 * done // max(want['bytes'], 1)
            if pct // 10 > shown:
                shown = pct // 10
                say('  %s: %d %% von %d MB' % (name, min(pct, 100), want['bytes'] // 1000000))
    if h.hexdigest() != want['sha256']:
        os.remove(part)
        raise ValueError('%s kam beschädigt an' % name)
    return part


def ensure(folder=None, get=requests.get, say=print):
    """Kartendaten im Ordner auf den Stand von GitHub bringen -> Beschreibung (dict).
    Ohne Netz geht es mit dem, was schon da ist. Missing, wenn nichts da ist."""
    folder = folder or DATA
    os.makedirs(folder, exist_ok=True)
    local = read_manifest(folder)
    try:
        r = get(URL + MANIFEST, timeout=30)
        r.raise_for_status()
        info = r.json()
        todo = [n for n in FILES if not _have(folder, info, n)]
        if todo:
            say('Lade Kartendaten von GitHub (Stand %s, %d Karten) …' % (info.get('updated', '?'), info.get('cards', 0)))
        parts = [_download(n, info['files'][n], folder, get, say) for n in todo]
        for n, part in zip(todo, parts):  # erst ersetzen, wenn alle da sind: Modell und Datenbank passen immer zusammen
            os.replace(part, os.path.join(folder, n))
        if todo or info != local:
            with open(os.path.join(folder, MANIFEST), 'w', encoding='utf-8') as f:
                json.dump(info, f, indent=1)
        return info
    except (requests.RequestException, ValueError, KeyError, OSError) as e:
        if local and all(os.path.exists(os.path.join(folder, n)) for n in FILES):
            say('Kartendaten nicht aktualisiert (%s). Weiter mit dem Stand %s.' % (e, local.get('updated', '?')))
            return local
        raise Missing('Keine Kartendaten: %s' % e) from e

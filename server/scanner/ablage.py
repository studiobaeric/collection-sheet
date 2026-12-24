"""Was der Kartenscanner auf dem PC speichert (#70), im Ordner DATA/scanner:

  einstellungen.json   Schlüssel für das Handy, Google-Anmeldung (Token mit DPAPI verschlüsselt, Datei-ID)
  ordner.json          Ordner mit Name, Ort, Fächern pro Seite und ihren Seiten (in Reihenfolge)
  laeufe.json          Scan-Läufe (neuer Ordner, Ordner aktualisieren, lose Karten)
  seiten/ID.json       je fotografierte Seite die erkannten Karten; ID.jpg das Foto, ID-roh.jpg bis zur Erkennung,
                       ID-nahfoto.jpg die Nahaufnahme einer Karte (nahFoto)

Alles bleibt im Speicher und wird bei jeder Änderung ganz geschrieben (erst in eine Hilfsdatei, dann umbenannt).
"""
import glob
import json
import os
import secrets
import threading
import time


def write_json(path, data):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def read_json(path, default):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def new_id(prefix):
    return '%s%s%s' % (prefix, time.strftime('%y%m%d%H%M%S'), secrets.token_hex(3))


def now():
    return time.strftime('%Y-%m-%d %H:%M:%S')


class Ablage:
    def __init__(self, folder):
        self.dir = folder
        os.makedirs(os.path.join(folder, 'seiten'), exist_ok=True)
        self.lock = threading.RLock()
        self.settings = read_json(self._p('einstellungen.json'), {})
        self.ordner = read_json(self._p('ordner.json'), {})
        self.laeufe = read_json(self._p('laeufe.json'), {})
        self.seiten = {}
        for path in glob.glob(os.path.join(folder, 'seiten', '*.json')):
            page = read_json(path, None)
            if page and page.get('id'):
                self.seiten[page['id']] = page
        if not self.settings.get('schluessel'):
            self.settings['schluessel'] = secrets.token_urlsafe(18)
            self.save_settings()

    def _p(self, *parts):
        return os.path.join(self.dir, *parts)

    def save_settings(self):
        write_json(self._p('einstellungen.json'), self.settings)

    def save_ordner(self):
        write_json(self._p('ordner.json'), self.ordner)

    def save_laeufe(self):
        write_json(self._p('laeufe.json'), self.laeufe)

    def save_seite(self, page):
        self.seiten[page['id']] = page
        write_json(self._p('seiten', page['id'] + '.json'), page)

    def remove_seite(self, page_id):
        """Seite mit allen ihren Fotos vom PC löschen"""
        self.seiten.pop(page_id, None)
        base = glob.escape(self._p('seiten', page_id))
        for path in glob.glob(base + '.*') + glob.glob(base + '-*'):
            try:
                os.remove(path)
            except OSError:
                pass

    def foto(self, page_id, kind=''):
        """Pfad eines Fotos: '' Foto der Seite, 'roh' bis zur Erkennung, 'nah3' Nahaufnahme von Karte 3 (roh, bis zur
        Erkennung), sonst die gespeicherte Nahaufnahme einer Karte (ihr nahFoto)"""
        return self._p('seiten', page_id + ('-' + kind if kind else '') + '.jpg')

"""Kartenscanner am PC (#70): Das Handy fotografiert Ordnerseiten über die Seite des PCs, der PC erkennt die Karten,
im Browser am PC prüft man jede Seite und übernimmt sie ins Sheet.

    Kartenscanner.exe            startet den Scanner (Konsole mit Status, PC-Seite öffnet sich im Browser)
    Kartenscanner.exe ORDNER     misst nur die Trefferquote der Fotos im Ordner (scanner.measure)

Abläufe (Lauf) vom Handy aus: neuer Ordner, Ordner aktualisieren (einzelne Seiten oder ganzer Ordner), lose Karten.
Seiten eines neuen Ordners und lose Karten gehen beim Übernehmen gleich ins Sheet. Eine Aktualisierung sammelt die
geprüften Seiten und gleicht beim Abschluss den ganzen Ordner ab (scanner.plan).
"""
import copy
import os
import queue
import shutil
import sys
import threading
import time
import traceback
from collections import Counter

import cv2
import numpy as np

from . import ablage, daten, plan, tabelle, vision

LANGS = ('DE', 'EN', 'FR', 'IT', 'ES', 'PT', 'NL', 'PL', 'JP', 'KO', 'ZH')  # wie im Sheet (LANGS in Code.gs)
CONDITIONS = ('', 'MT', 'NM', 'EX', 'GD', 'LP', 'PL', 'PO')
VARIANTS = ('base', 'reverse', 'firstEdition', 'cosmic')  # wie VARIANT_LABELS in src/Code.gs
FAECHER = {4: (2, 2), 9: (3, 3), 12: (3, 4)}  # Fächer pro Seite -> (Spalten, Reihen)
PHOTO_MAX = 2400            # lange Seite des gespeicherten Fotos
SCAN_MAX = 3000             # so groß erkennt der Scanner (wie bei der Messung, scanner.measure)
UNSURE_SCORE = 0.75         # darunter ist der beste Treffer unsicher
UNSURE_GAP = 0.03           # oder eine andere Karte liegt so knapp dahinter, und die Nummer passt nicht
SHOW = 12                   # so viele Treffer je Karte sieht die PC-Seite (zwei Reihen, #80)
BESTAND_FRISCH = 300        # Sekunden: so lange plant eine Seite mit der Sammlung aus der letzten Antwort (#86)
MAX_FACH = 60               # Fächer im Raster der PC-Seite (wächst mit der Zahl der Karten)
# Schärfe einer Seite (Median der Karten, vision.sharpness), gemessen an Erics HD-Fotos (#74): scharf 13,6 bis 23,6;
# mit 1,5 Pixeln Unschärfe (Gauß, auf SCAN_MAX) nur 5,9 bis 9,4, dann liest der Scanner 11 statt 33 von 55 Nummern.
SHARP_PHOTO = 10.0
# In der Vorschau (640 px) sind die Karten klein, nur starke Unschärfe ist zu sehen: scharf 3,8 bis 6,0, mit 4 Pixeln
# 1,2 bis 2,4, mit 6 Pixeln 1,4 bis 1,7. Darunter löst das Handy nicht selbst aus (Fokus sucht noch, zu nah dran).
SHARP_PREVIEW = 2.0


class Fehler(Exception):
    """Für die Seite: Text, den der Nutzer liest"""


def decode(data):
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) if data else None
    if img is None:
        raise Fehler('Das Foto ließ sich nicht lesen. Bitte noch einmal fotografieren.')
    return img


def shrink(img, longest):
    h, w = img.shape[:2]
    k = longest / max(h, w)
    return img if k >= 1 else cv2.resize(img, (round(w * k), round(h * k)), interpolation=cv2.INTER_AREA)


def outlines(img):
    """Karten im Bild -> (Umrisse für die Handy-Seite: Ecken als Anteil von Breite und Höhe, Ecken in Pixeln)"""
    h, w = img.shape[:2]
    quads = vision.find_cards(img)
    return [[[round(float(x) / w, 4), round(float(y) / h, 4)] for x, y in q] for q in quads], quads


def sharpness(img, quads):
    """Schärfe der Seite: Median über die Karten (vision.sharpness), None ohne Karte"""
    return round(float(np.median([vision.sharpness(vision.warp(img, q)) for q in quads])), 1) if len(quads) else None


def unsure(cands):
    if not cands:
        return True
    best = cands[0]
    other = next((c for c in cands[1:] if c['id'] != best['id']), None)
    return best['score'] < UNSURE_SCORE or (not best.get('numberMatch') and other is not None
                                            and other['score'] > best['score'] - UNSURE_GAP)


def card_of(res, lang=''):
    """Ergebnis von vision.scan für eine Karte -> Karte der Seite"""
    return {'quad': res['quad'], 'bild': res['crop'], 'nummer': res['number'], 'kandidaten': res['candidates'],
            'wahl': 0, 'eigene': None, 'sprache': res.get('lang') or lang, 'variante': 'base', 'zustand': '',
            'weg': False, 'neuesExemplar': False, 'exemplar': '', 'unsicher': unsure(res['candidates']),
            'vektor': res.get('vektor')}


class Scanner:
    """Zustand und Abläufe; web.py ruft die Methoden auf. recognize(img, whole, quads=None) -> vision.scan-Ergebnis,
    recognize.similar(vektor, ids) -> {id: Ähnlichkeit} (vision.similarity)"""

    def __init__(self, folder, recognize=None, connect=tabelle.Tabelle):
        self.ab = ablage.Ablage(os.path.join(folder, 'scanner'))
        self.lock = self.ab.lock
        self.recognize = recognize
        self.connect = connect
        self.ready = threading.Event()
        if recognize:
            self.ready.set()
        self.status = '' if recognize else 'Kartendaten werden geladen …'
        self.todo = queue.Queue()   # ('seite', id) | ('nah', id, i): erkennen
        self.send = queue.Queue()   # ('seite', id) | ('lauf', id): ins Sheet
        self.bestand = None
        self.bestand_zeit = 0.0
        self.sheet_error = ''
        self.sheet_info = {}
        self.anfragen = {}          # Lauf -> [{id, art, seite, karte, text}] vom PC ans Handy
        self.tab = None
        self.anmeldung = None     # tabelle.Anmeldung, solange der Browser bei Google ist
        g = self.ab.settings.get('google')
        if g:
            try:
                self.tab = connect(tabelle.entschluesseln(g['refresh']), g['datei'])
            except (ValueError, OSError):  # z. B. Einstellungen von einem anderen Windows-Konto kopiert
                self.sheet_error = 'Die gespeicherte Google-Anmeldung lässt sich nicht lesen. Bitte oben neu anmelden.'
        for p in self.ab.seiten.values():  # nach einem Neustart: Unerkanntes und Unversandtes weiter
            if p['status'] == 'erkennt':
                self.todo.put(('seite', p['id']))
            elif p['status'] == 'senden':
                self.send.put(('seite', p['id']))
            if p['status'] != 'verworfen':
                for i, c in enumerate(p.get('karten') or []):
                    if c.get('nahLaeuft'):  # sonst hinge „Nahaufnahme wird erkannt …“ für immer
                        self.todo.put(('nah', p['id'], i))
        for lauf in self.ab.laeufe.values():
            if lauf.get('status') == 'senden':
                self.send.put(('lauf', lauf['id']))

    def start(self):
        threading.Thread(target=self._loop, args=(self.todo, self._recognize_job), daemon=True).start()
        threading.Thread(target=self._loop, args=(self.send, self._send_job), daemon=True).start()
        if self.tab:
            threading.Thread(target=self.refresh, daemon=True).start()

    def _loop(self, q, job):
        while True:
            item = q.get()
            try:
                job(*item)
            except Exception:  # noqa: BLE001 - ein Fehler bei einer Seite darf den Scanner nicht anhalten
                traceback.print_exc()

    # ------------------------------------------------------------------
    # Sheet
    # ------------------------------------------------------------------

    def google_start(self, redirect):
        """Adresse für den Browser: Google-Anmeldung mit Datei-Auswahl, zurück an redirect (PC-Seite /google)"""
        self.anmeldung = tabelle.Anmeldung(redirect)
        return self.anmeldung.start()

    def google_fertig(self, params):
        """Rückleitung von Google: Anmeldung speichern, die Tabelle im Hintergrund fragen (Ergebnis zeigt die PC-Seite)"""
        if not self.anmeldung:
            raise Fehler('Diese Anmeldung ist abgelaufen. Bitte im Kartenscanner noch einmal „Mit Google anmelden“.')
        try:
            refresh, datei = self.anmeldung.fertig(params)
        except tabelle.Fehler as e:
            raise Fehler(str(e)) from e
        self.anmeldung = None
        self.set_google(refresh, datei)
        # nicht hier warten: antwortet die neue Tabelle erst nach Minuten, lüde die Rückleitungsseite so lange (#91)
        threading.Thread(target=self.refresh, daemon=True).start()

    def set_google(self, refresh, datei):
        # das alte Token nicht zurückgeben: Google widerriefe damit den ganzen Zugang des Kontos, auch das neue
        with self.lock:
            self.tab, self.sheet_info, self.sheet_error, self.bestand = self.connect(refresh, datei), {}, '', None
            self.ab.settings['google'] = {'refresh': tabelle.verschluesseln(refresh), 'datei': datei}
            self.ab.settings.pop('code', None)  # Verbindungscode bis 1.3.2
            self.ab.save_settings()

    def abmelden(self):
        with self.lock:
            old = self.ab.settings.pop('google', None)
            self.ab.save_settings()
            self.tab, self.sheet_info, self.sheet_error, self.bestand = None, {}, '', None
        if old:
            self._revoke(old)
        return {}

    @staticmethod
    def _revoke(g):
        try:
            tabelle.abmelden(tabelle.entschluesseln(g['refresh']))
        except (ValueError, OSError, KeyError):
            pass

    def refresh(self):
        """Exemplare aus dem Sheet holen -> Liste oder None (dann steht der Grund in sheet_error)"""
        if not self.tab:
            return None
        tab = self.tab
        try:
            if not self.sheet_info:
                self.sheet_info = tab.call('hallo')
            rows = tab.call('bestand')['rows']
        except tabelle.Fehler as e:
            self.sheet_error = str(e)
            return None
        with self.lock:
            self.bestand, self.sheet_error, self.bestand_zeit = rows, '', time.time()
        return rows

    def _need_sheet(self):
        if not self.tab:
            raise Fehler('Bitte zuerst oben mit Google anmelden und deine Sammlung wählen.')
        rows = self.refresh()
        if rows is None:
            raise Fehler(self.sheet_error)
        return rows

    def sheet_call(self, aktion, **data):
        if not self.tab:
            raise Fehler('Bitte zuerst oben mit Google anmelden und deine Sammlung wählen.')
        try:
            return self.tab.call(aktion, **data)
        except tabelle.Fehler as e:
            raise Fehler(str(e)) from e

    # ------------------------------------------------------------------
    # Läufe (Handy)
    # ------------------------------------------------------------------

    def sheet_binders(self):
        """Ordnernamen, die im Sheet stehen, aber auf diesem PC fehlen (z. B. neuer PC)"""
        mine = {o['name'].casefold() for o in self.ab.ordner.values()}
        names = {(r.get('ordner') or '').strip() for r in self.bestand or []}
        return sorted(n for n in names if n and n.casefold() not in mine)

    def start_info(self):
        with self.lock:
            binders = [{'id': o['id'], 'name': o['name'], 'ort': o.get('ort', ''), 'faecher': o['faecher'],
                        'seiten': len(o['seiten'])} for o in sorted(self.ab.ordner.values(), key=lambda o: o['name'])]
            open_ = [self._lauf_brief(l) for l in self.ab.laeufe.values() if l['status'] == 'offen' and not l['fertig']]
            return {'ordner': binders, 'nurSheet': self.sheet_binders(), 'offen': open_,
                    'verbunden': bool(self.tab) and not self.sheet_error, 'faecher': sorted(FAECHER)}

    def _lauf_brief(self, lauf):
        o = self.ab.ordner.get(lauf.get('ordner') or '')
        return {'id': lauf['id'], 'art': lauf['art'], 'modus': lauf.get('modus'), 'ordner': o['name'] if o else '',
                'faecher': o['faecher'] if o else 9, 'seiten': len(lauf['seiten'])}

    def new_lauf(self, art, name='', ort='', faecher=9, zuordnen=True, ordner='', modus='seiten'):
        faecher = int(faecher or 9)
        if faecher not in FAECHER:
            raise Fehler('Fächer pro Seite: 4, 9 oder 12.')
        with self.lock:
            binder = None
            if art == 'neu':
                name = ' '.join(str(name or '').split())[:60]
                if not name:
                    raise Fehler('Bitte einen Namen für den Ordner eingeben.')
                taken = {o['name'].casefold() for o in self.ab.ordner.values()} | {n.casefold() for n in self.sheet_binders()}
                if name.casefold() in taken:
                    raise Fehler('Einen Ordner „%s“ gibt es schon. Bitte einen anderen Namen wählen.' % name)
                binder = {'id': ablage.new_id('o'), 'name': name, 'ort': ' '.join(str(ort or '').split())[:80],
                          'faecher': faecher, 'seiten': [], 'angelegt': ablage.now()}
                modus = None
            elif art == 'aktualisieren':
                binder = self.ab.ordner.get(ordner)
                if not binder:
                    if ordner not in self.sheet_binders():
                        raise Fehler('Diesen Ordner gibt es nicht mehr. Bitte neu wählen.')
                    # nur im Sheet bekannt: auf diesem PC anlegen, ohne gespeicherte Seiten
                    binder = {'id': ablage.new_id('o'), 'name': ordner, 'ort': '', 'faecher': faecher, 'seiten': [],
                              'angelegt': ablage.now()}
                if modus not in ('seiten', 'ganz') or not binder['seiten']:
                    modus = 'ganz'  # ohne gespeicherte Seiten gibt es nichts, womit sich einzelne Seiten vergleichen
            elif art == 'lose':
                modus, zuordnen = None, False
            else:
                raise Fehler('Unbekannter Ablauf.')
            if binder:
                self.ab.ordner[binder['id']] = binder
                self.ab.save_ordner()
            lauf = {'id': ablage.new_id('l'), 'art': art, 'modus': modus, 'ordner': binder['id'] if binder else None,
                    'zuordnen': bool(zuordnen), 'status': 'offen', 'fertig': False, 'start': ablage.now(),
                    'seiten': [], 'wahl': 'behalten', 'einzeln': {}}
            self.ab.laeufe[lauf['id']] = lauf
            self.ab.save_laeufe()
            return self._lauf_brief(lauf)

    def _lauf(self, lauf_id):
        lauf = self.ab.laeufe.get(lauf_id)
        if not lauf:
            raise Fehler('Diesen Scan gibt es nicht mehr. Bitte am Handy neu starten.')
        return lauf

    def lauf_status(self, lauf_id):
        """Für das Handy: Seiten (mit Kartenzahl und Seitennummer), Anfragen vom PC, nicht fotografierte Seiten"""
        with self.lock:
            lauf = self._lauf(lauf_id)
            binder = self.ab.ordner.get(lauf.get('ordner') or '')
            pages = [self.ab.seiten[s] for s in lauf['seiten'] if s in self.ab.seiten]
            stored = binder['seiten'] if binder else []
            nr_of = {sid: i + 1 for i, sid in enumerate(stored)}
            out = []
            for p in pages:
                if not self._counts(p):
                    continue
                out.append({'id': p['id'], 'status': p['status'], 'karten': len(p.get('karten') or []),
                            'nr': p['nr'], 'ersetzt': p.get('ersetzt'), 'ersetztNr': nr_of.get(p.get('ersetzt')),
                            'doppelt': p.get('doppelt'), 'fehler': p.get('fehler', '')})
            taken = {p.get('ersetzt') for p in pages if p['status'] != 'verworfen'}
            missing = [{'id': sid, 'nr': nr_of[sid], 'karten': len(self.ab.seiten[sid].get('karten') or [])}
                       for sid in stored if sid in self.ab.seiten and sid not in taken] if lauf['art'] == 'aktualisieren' else []
            return dict(self._lauf_brief(lauf), status=lauf['status'], fertig=lauf['fertig'], seitenListe=out,
                        gespeichert=[{'id': sid, 'nr': nr_of[sid]} for sid in stored],
                        nichtFotografiert=missing if lauf['modus'] == 'ganz' else [],
                        anfragen=self.anfragen.get(lauf_id, []), andere=self._requests(but=lauf_id),
                        bereit=self.ready.is_set())

    def _requests(self, but=None):
        """Offene Anfragen vom PC ans Handy aus allen Scans, mit ihrem Scan: Das Handy wechselt dafür hin"""
        out = []
        for lauf_id, reqs in self.anfragen.items():
            lauf = self.ab.laeufe.get(lauf_id)
            if lauf_id != but and lauf and lauf['status'] == 'offen':
                out += [dict(a, lauf=self._lauf_brief(lauf)) for a in reqs]
        return out

    def phone_requests(self):
        """Handy außerhalb der Kamera (Start, nach „Fertig“): Will der PC etwas, öffnet es dafür die Kamera"""
        with self.lock:
            return {'anfragen': self._requests()}

    def preview(self, data):
        """Vorschau vom Handy -> Umrisse und Schärfe. Das Handy löst nur bei scharfem Bild selbst aus"""
        img = shrink(decode(data), 1280)
        quads, found = outlines(img)
        sharp = sharpness(img, found)
        return {'umrisse': quads, 'schaerfe': sharp, 'unscharf': sharp is not None and sharp < SHARP_PREVIEW}

    def photo(self, lauf_id, data, seite='', nah=None, anfrage=''):
        """Foto vom Handy speichern und zur Erkennung geben -> {seite, nr, umrisse, unscharf}. seite: diese Seite neu
        aufnehmen; nah: Nummer der Karte auf dieser Seite für eine Nahaufnahme"""
        img = decode(data)
        small = shrink(img, 1600)
        quads, found = outlines(small)
        sharp = None
        if nah is None:  # Schärfe der Seite, so groß, wie der Scanner die Karten liest
            big = shrink(img, SCAN_MAX)
            sharp = sharpness(big, [q * (big.shape[1] / small.shape[1]) for q in found])
        blurry = sharp is not None and sharp < SHARP_PHOTO
        with self.lock:
            lauf = self._lauf(lauf_id)
            if lauf['status'] != 'offen':
                raise Fehler('Dieser Scan ist schon abgeschlossen.')
            if seite and nah is not None and anfrage not in [a['id'] for a in self.anfragen.get(lauf_id, [])]:
                # die Anfrage gilt nicht mehr (z. B. am PC eine Karte gelöscht): sonst landet das Foto bei einer anderen Karte
                raise Fehler('Diese Nahaufnahme braucht der PC nicht mehr.')
            req = next((a for a in self.anfragen.get(lauf_id, []) if a['id'] == anfrage), {})
            if anfrage:
                self.anfragen[lauf_id] = [a for a in self.anfragen.get(lauf_id, []) if a['id'] != anfrage]
            if seite and nah is not None:
                page = self.ab.seiten.get(seite)
                if not page or not 0 <= int(nah) < len(page.get('karten') or []):
                    raise Fehler('Diese Karte gibt es nicht mehr.')
                with open(self.ab.foto(seite, 'nah%d' % int(nah)), 'wb') as f:
                    f.write(data)
                page['karten'][int(nah)]['nahLaeuft'] = True
                page['aenderung'] = page.get('aenderung', 0) + 1
                self.ab.save_seite(page)
                self.todo.put(('nah', seite, int(nah)))
                return {'seite': seite, 'nr': page['nr'], 'umrisse': quads, 'unscharf': False}
            if seite:
                page = self.ab.seiten.get(seite)
                if not page or page['lauf'] != lauf_id:
                    raise Fehler('Diese Seite gibt es nicht mehr.')
                if page['status'] in ('senden', 'uebernommen'):
                    raise Fehler('Diese Seite ist schon im Sheet.')
                self._drop_nah(page['id'], page.get('karten') or [])
                page.update(status='erkennt', karten=[], fehler='', aenderung=page.get('aenderung', 0) + 1,
                            foto=page.get('foto', 0) + 1)
                try:
                    os.remove(self.ab.foto(page['id']))  # bis zur Erkennung zeigt die PC-Seite das neue Rohfoto
                except OSError:
                    pass
            else:
                nr = 1 + sum(1 for s in lauf['seiten'] if self._counts(self.ab.seiten.get(s, {})))
                page = {'id': ablage.new_id('s'), 'lauf': lauf_id, 'ordner': lauf.get('ordner'), 'nr': nr,
                        'status': 'erkennt', 'karten': [], 'zeit': ablage.now(), 'aenderung': 0, 'ersetzt': None,
                        'ersetztFest': False, 'doppelt': None}
                if 'ersetzt' in req or 'nach' in req:  # aus der Ordneransicht (#72): Platz steht fest
                    page.update(ersetzt=req.get('ersetzt'), ersetztFest=True)
                    if 'nach' in req:
                        page['nach'] = req['nach']
                lauf['seiten'].append(page['id'])
                self.ab.save_laeufe()
            with open(self.ab.foto(page['id'], 'roh'), 'wb') as f:
                f.write(data)
            h, w = img.shape[:2]
            page.update(breite=w, hoehe=h, schaerfe=sharp, unscharf=blurry)
            self.ab.save_seite(page)
            self.todo.put(('seite', page['id']))
            return {'seite': page['id'], 'nr': page['nr'], 'umrisse': quads, 'unscharf': blurry}

    def delete_page(self, page_id):
        with self.lock:
            page = self.ab.seiten.get(page_id)
            if not page:
                return
            if page['status'] in ('senden', 'uebernommen'):
                raise Fehler('Diese Seite ist schon im Sheet.')
            page['status'] = 'verworfen'
            self.ab.save_seite(page)
            self._drop_nah(page_id, page.get('karten') or [])
            for f in ('', 'roh'):
                try:
                    os.remove(self.ab.foto(page_id, f))
                except OSError:
                    pass
            lauf = self.ab.laeufe.get(page['lauf'])
            for q in self._run_pages(lauf) if lauf else []:  # was hinter ihr eingefügt war, rückt an ihre Stelle (#72)
                if q.get('nach') == page_id:
                    q['nach'] = page.get('nach')
                    self.ab.save_seite(q)
            for a in self.anfragen.get(page['lauf'], []):
                if a.get('nach') == page_id:
                    a['nach'] = page.get('nach')
            self._renumber(page['lauf'])
            self._doubles(lauf)

    def keep_both(self, page_id, other_id):
        """PC: zwei als doppelt markierte Seiten sind verschiedene Seiten -> die Warnung kommt für dieses Paar nicht wieder"""
        with self.lock:
            page, other = self.ab.seiten.get(page_id), self.ab.seiten.get(other_id)
            if not page or not other or page['lauf'] != other['lauf']:
                raise Fehler('Diese Seiten gibt es nicht mehr.')
            lauf = self.ab.laeufe[page['lauf']]
            first, later = sorted((page, other), key=lambda p: lauf['seiten'].index(p['id']))
            later['nichtDoppelt'] = sorted(set(later.get('nichtDoppelt') or []) | {first['id']})
            self.ab.save_seite(later)
            self._doubles(lauf)

    def _renumber(self, lauf_id):
        lauf = self.ab.laeufe.get(lauf_id)
        n = 0
        for sid in lauf['seiten'] if lauf else []:
            p = self.ab.seiten.get(sid)
            if p and self._counts(p):
                n += 1
                if p['nr'] != n:
                    p['nr'] = n
                    self.ab.save_seite(p)

    @staticmethod
    def _counts(p):
        """zählt bei der Nummer der Fotos eines Laufs mit (nicht verworfen, keine Löschung oder Fassung einer gespeicherten
        Seite: die hat das Handy nicht fotografiert)"""
        return bool(p) and p.get('status') != 'verworfen' and not p.get('loeschen') and not p.get('kopie')

    def set_replaces(self, page_id, ersetzt):
        """Handy: welche gespeicherte Seite das Foto ersetzt (None: neue Seite)"""
        with self.lock:
            page = self.ab.seiten[page_id]
            binder = self.ab.ordner.get(page.get('ordner') or '')
            if ersetzt and (not binder or ersetzt not in binder['seiten']):
                raise Fehler('Diese Seite gibt es im Ordner nicht.')
            page.update(ersetzt=ersetzt or None, ersetztFest=True)
            self.ab.save_seite(page)
            self._drop_copies(page)

    def finish(self, lauf_id):
        """Handy: alle Seiten fotografiert"""
        with self.lock:
            lauf = self._lauf(lauf_id)
            lauf['fertig'] = True
            self.ab.save_laeufe()
            self.anfragen.pop(lauf_id, None)

    # ------------------------------------------------------------------
    # Erkennen
    # ------------------------------------------------------------------

    def _recognize_job(self, kind, page_id, slot=None):
        self.ready.wait()
        path = self.ab.foto(page_id, 'roh' if kind == 'seite' else 'nah%d' % slot)
        try:
            with open(path, 'rb') as f:
                img = shrink(decode(f.read()), SCAN_MAX)
            res = self.recognize(img, whole=kind != 'seite')
        except (OSError, Fehler) as e:
            with self.lock:
                page = self.ab.seiten.get(page_id)
                if page and kind == 'seite':
                    page.update(status='fehler', fehler=str(e))
                    self.ab.save_seite(page)
                elif page and slot < len(page['karten']):  # Nahaufnahme: die Karte bleibt, wie sie war
                    page['karten'][slot].pop('nahLaeuft', None)
                    self.ab.save_seite(page)
            return
        with self.lock:
            page = self.ab.seiten.get(page_id)
            if not page or page['status'] == 'verworfen':
                return
            if kind == 'seite':
                langs = Counter(r.get('lang') for r in res if r.get('lang'))
                fallback = langs.most_common(1)[0][0] if langs else 'DE'
                page['karten'] = [card_of(r, fallback) for r in res]
                cv2.imwrite(self.ab.foto(page_id), shrink(img, PHOTO_MAX), [cv2.IMWRITE_JPEG_QUALITY, 85])
                page.update(status='bereit', fehler='', foto=page.get('foto', 0) + 1)
                self._match(page)
            elif res and slot < len(page['karten']) and page['status'] in ('bereit', 'geprueft', 'fehler'):
                big = max(res, key=lambda r: cv2.contourArea(np.float32(r['quad'])))
                old = page['karten'][slot]
                new = card_of(big, old.get('sprache') or 'DE')
                nid = ablage.new_id('n')  # die Nahaufnahme bleibt: am PC lassen sich die Ecken der Karte darin anpassen
                cv2.imwrite(self.ab.foto(page_id, nid), shrink(img, PHOTO_MAX), [cv2.IMWRITE_JPEG_QUALITY, 85])
                self._drop_nah(page_id, [old])
                new.update(quad=old['quad'], nah=True, nahFoto=nid, nahQuad=big['quad'], variante=old.get('variante', 'base'),
                           zustand=old.get('zustand', ''))
                if 'fach' in old:
                    new['fach'] = old['fach']
                page['karten'][slot] = new
                page['aenderung'] = page.get('aenderung', 0) + 1
            elif slot < len(page['karten']):  # nichts erkannt oder die Seite ist schon im Sheet: die Karte bleibt
                page['karten'][slot].pop('nahLaeuft', None)
            self.ab.save_seite(page)
        try:
            os.remove(path)
        except OSError:
            pass

    def _match(self, page):
        """Gespeicherte Seite, die das Foto ersetzt (beim Aktualisieren), und doppelte Fotos im selben Lauf"""
        lauf = self.ab.laeufe.get(page['lauf'])
        ids = plan.ids_of(page)
        others = [self.ab.seiten[s] for s in lauf['seiten'] if s != page['id'] and s in self.ab.seiten
                  and self.ab.seiten[s]['status'] not in ('verworfen', 'erkennt')]
        self._doubles(lauf)
        binder = self.ab.ordner.get(page.get('ordner') or '')
        if lauf['art'] == 'aktualisieren' and binder and not page.get('ersetztFest'):
            stored = [(s, plan.ids_of(self.ab.seiten[s])) for s in binder['seiten'] if s in self.ab.seiten]
            page['ersetzt'] = plan.match(ids, stored, {p.get('ersetzt') for p in others if not p.get('kopie')})
        self._drop_copies(page)

    def _drop_copies(self, page):
        """Ein Foto ersetzt eine gespeicherte Seite: Ihre Fassung ohne verschobene Karte (kopie) gilt nicht mehr"""
        if page.get('ersetzt') and not page.get('kopie'):
            lauf = self.ab.laeufe.get(page['lauf'])
            for p in self._run_pages(lauf):
                if p.get('kopie') and p.get('ersetzt') == page['ersetzt']:
                    self.delete_page(p['id'])

    def _doubles(self, lauf):
        """Doppelt fotografiert: Jede Seite zeigt auf die erste frühere Seite des Laufs mit fast denselben Karten
        ('doppelt'), außer der Nutzer hat beide behalten ('nichtDoppelt'). Neu nach jeder Erkennung, Änderung, Verwerfen."""
        seen = []
        for sid in lauf['seiten'] if lauf else []:
            p = self.ab.seiten.get(sid)
            if not p or p['status'] in ('verworfen', 'erkennt') or p.get('kopie'):
                continue
            ids = plan.ids_of(p)
            new = next((q['id'] for q in seen if len(ids) >= 2 and q['id'] not in (p.get('nichtDoppelt') or [])
                        and plan.overlap(ids, plan.ids_of(q)) >= max(2, 0.8 * len(ids))), None)
            if p.get('doppelt') != new:
                p['doppelt'] = new
                self.ab.save_seite(p)
            seen.append(p)

    # ------------------------------------------------------------------
    # Prüfen am PC
    # ------------------------------------------------------------------

    def pc_state(self):
        with self.lock:
            laeufe = []
            for lauf in sorted(self.ab.laeufe.values(), key=lambda l: l['start']):
                pages = [self.ab.seiten[s] for s in lauf['seiten'] if s in self.ab.seiten]
                pages = [p for p in pages if p['status'] != 'verworfen']
                if lauf['status'] == 'abgeschlossen' and not any(p['status'] == 'senden' for p in pages):
                    continue
                binder = self.ab.ordner.get(lauf.get('ordner') or '')
                laeufe.append(dict(self._lauf_brief(lauf), status=lauf['status'], fertig=lauf['fertig'],
                                   fehler=lauf.get('fehler', ''), zuordnen=lauf['zuordnen'],
                                   ort=binder.get('ort', '') if binder else '',
                                   seitenListe=[self._page_brief(p, binder) for p in pages]))
            return {'bereit': self.ready.is_set(), 'status': self.status, 'verbunden': bool(self.tab),
                    'wartet': bool(getattr(self.tab, 'wartend', 0)), 'anmeldung': bool(self.ab.settings.get('google')),
                    'tabelle': self.sheet_info.get('tabelle', ''), 'tabelleFehler': self.sheet_error,
                    'laeufe': laeufe, 'ordner': [{'id': o['id'], 'name': o['name'], 'seiten': len(o['seiten'])}
                                                 for o in sorted(self.ab.ordner.values(), key=lambda o: o['name'])]}

    def _page_brief(self, p, binder=None):
        karten = p.get('karten') or []
        stored = binder['seiten'] if binder else []
        return {'loeschen': bool(p.get('loeschen')), 'kopie': bool(p.get('kopie')), 'ordnerId': binder['id'] if binder else '',
                'ersetztNr': stored.index(p['ersetzt']) + 1 if p.get('ersetzt') in stored else None,'id': p['id'], 'nr': p['nr'], 'status': p['status'], 'karten': len(karten), 'aenderung': p.get('aenderung', 0),
                'unsicher': sum(1 for c in karten if c.get('unsicher') and not c.get('weg')),
                'doppelt': p.get('doppelt'), 'fehler': p.get('fehler', '')}

    def _infos(self, lauf, page):
        """Was beim Übernehmen mit jeder Karte passiert (für die Prüfseite)"""
        bestand = self.bestand or []
        binder = self.ab.ordner.get(lauf.get('ordner') or '')
        if lauf['art'] == 'aktualisieren':
            keep, pages = self._update_parts(lauf, binder)
            if page['id'] not in [p['id'] for p in pages]:
                pages = pages + [page]
            infos = plan.plan_update(binder['name'], keep, pages, bestand, lauf['zuordnen'])[1]
            return [infos.get((page['id'], i), {'aktion': 'neu'}) for i in range(len(page['karten']))]
        reserved = []
        for s in lauf['seiten']:  # was andere Seiten schon für sich vorgemerkt haben, ist vergeben
            p = self.ab.seiten.get(s)
            if p and p['id'] != page['id'] and p['status'] in ('senden',):
                reserved += [op['eid'] for op in p.get('ops') or [] if op['op'] == 'zuordnen']
        return plan.plan_page(page, binder['name'] if binder else '', bestand, lauf['zuordnen'], reserved)[1]

    def _update_parts(self, lauf, binder):
        """Aktualisierung -> (Kartenlisten der Seiten, die bleiben; geprüfte und offene neue Seiten in Fotoreihenfolge)"""
        pages = [self.ab.seiten[s] for s in lauf['seiten'] if s in self.ab.seiten]
        pages = [p for p in pages if p['status'] in ('bereit', 'geprueft', 'senden', 'uebernommen')]
        if lauf['modus'] == 'ganz':
            return [], pages
        gone = {p.get('ersetzt') for p in pages}
        return [plan.ids_of(self.ab.seiten[s]) for s in binder['seiten'] if s in self.ab.seiten and s not in gone], pages

    def page_detail(self, page_id):
        with self.lock:
            page = self.ab.seiten.get(page_id)
            if not page:
                raise Fehler('Diese Seite gibt es nicht mehr.')
            lauf = self.ab.laeufe[page['lauf']]
            binder = self.ab.ordner.get(lauf.get('ordner') or '')
            out = {k: v for k, v in page.items() if k != 'karten'}
            infos = self._infos(lauf, page) if page['status'] != 'erkennt' else []
            karten = []
            for i, c in enumerate(page.get('karten') or []):
                k = dict(c, info=infos[i] if i < len(infos) else {}, gewaehlt=plan.chosen(dict(c, weg=False)))
                k['kandidaten'] = c['kandidaten'][:SHOW]
                k.pop('vektor', None)
                karten.append(k)
            stored = binder['seiten'] if binder else []
            fehlend, moved = self._warnings(lauf, binder, page)
            for i, m in moved.items():
                karten[i]['verschoben'] = m
            out.update(fehlend=fehlend, ordnerId=binder['id'] if binder else '', gespeichert=[
                {'id': sid, 'nr': n + 1} for n, sid in enumerate(stored)] if lauf.get('modus') == 'seiten' else [])
            out.update(karten=karten, art=lauf['art'], modus=lauf.get('modus'), zuordnen=lauf['zuordnen'],
                       ordner=binder['name'] if binder else '', faecher=binder['faecher'] if binder else 9,
                       ersetztNr=stored.index(page['ersetzt']) + 1 if page.get('ersetzt') in stored else None)
            return out

    def similar(self, page_id, i, ids):
        """PC-Suche: Ähnlichkeit der Karte i zu den gefundenen Karten -> {'werte': {id: Ähnlichkeit}}. Leer bei Karten
        ohne Bildvektor (vor 1.3.1 erkannt) und solange die Kartendaten laden."""
        with self.lock:
            page = self.ab.seiten.get(page_id)
            karten = (page or {}).get('karten') or []
            vec = karten[int(i)].get('vektor') if 0 <= int(i) < len(karten) else None
        if not vec or not self.ready.is_set():
            return {'werte': {}}
        return {'werte': self.recognize.similar(vec, [str(x) for x in ids][:3000])}  # alle Kandidaten einer Namenssuche

    def _editable(self, page_id):
        page = self.ab.seiten.get(page_id)
        if not page or page['status'] not in ('bereit', 'geprueft', 'fehler'):
            raise Fehler('Diese Seite lässt sich gerade nicht ändern.')
        return page

    def _changed(self, page):
        if page['status'] == 'geprueft':
            page['status'] = 'bereit'
        page['aenderung'] = page.get('aenderung', 0) + 1
        self._match(page)
        self.ab.save_seite(page)

    def _drop_nah(self, page_id, cards):
        """Gespeicherte Nahaufnahmen dieser Karten löschen (die Karte ist weg oder neu erkannt)"""
        for c in cards:
            if c.get('nahFoto'):
                try:
                    os.remove(self.ab.foto(page_id, c['nahFoto']))
                except OSError:
                    pass

    def change_card(self, page_id, i, ch):
        with self.lock:
            page = self._editable(page_id)
            card = page['karten'][int(i)]
            msg = ''
            if 'wahl' in ch:
                n = int(ch['wahl'])
                if not 0 <= n < len(card['kandidaten']):
                    raise Fehler('Diesen Treffer gibt es nicht.')
                card.update(wahl=n, eigene=None, unsicher=False, nummerEingabe='')  # eine alte Eingabe passt nicht mehr
            if ch.get('eigene'):
                e = ch['eigene']
                card.update(eigene={k: str(e.get(k) or '') for k in ('id', 'name', 'localId', 'setId', 'setName', 'image')},
                            unsicher=False, nummerEingabe='')
                num = vision.parse_number(card.get('nummer'))  # wie bei den Treffern: passt die gelesene Nummer? (Raster, #100)
                card['eigene']['numberMatch'] = bool(num) and vision.num_match(card['eigene']['localId'], num['num'])
                if not card['eigene']['id']:
                    raise Fehler('Diese Karte hat keine tcgdex-ID.')
            if 'nummer' in ch:
                msg = self._by_number(card, ch['nummer'])
            if ch.get('variante') in VARIANTS:
                card['variante'] = ch['variante']
            if ch.get('zustand') in CONDITIONS:
                card['zustand'] = ch['zustand']
            if ch.get('sprache') in LANGS:
                card['sprache'] = ch['sprache']
            for k in ('weg', 'neuesExemplar', 'nichtVerschoben'):
                if k in ch:
                    card[k] = bool(ch[k])
            if 'exemplar' in ch:
                card['exemplar'] = str(ch['exemplar'] or '')
            self._changed(page)
            return {'meldung': msg}

    def set_quad(self, page_id, i, quad, nah=False):
        """PC: Rechteck einer Karte verschoben oder angepasst (i) oder neu aufgezogen (i None): Die Karte darin wird
        neu erkannt -> {i: Stelle der Karte}. Variante und Zustand bleiben, die Treffer kommen neu. nah: die Ecken der
        Karte i in ihrer Nahaufnahme statt im Foto der Seite"""
        q = np.clip(np.float32(quad).reshape(4, 2), 0, 1)
        if not np.isfinite(q).all() or cv2.contourArea(q) < 0.002:
            raise Fehler('Das Rechteck ist zu klein für eine Karte.')
        with self.lock:
            page = self._editable(page_id)
            card = None if i is None else page['karten'][int(i)]
            if nah and not (card or {}).get('nahFoto'):
                raise Fehler('Diese Karte hat keine Nahaufnahme (mehr).')
            paths = (self.ab.foto(page_id, card['nahFoto']),) if nah else (self.ab.foto(page_id), self.ab.foto(page_id, 'roh'))
            path = next((p for p in paths if os.path.exists(p)), None)
        if not path:
            raise Fehler('Das Foto dieser Seite fehlt.')
        if not self.ready.is_set():
            raise Fehler('Die Kartendaten werden noch geladen. Bitte gleich noch einmal.')
        with open(path, 'rb') as f:
            img = decode(f.read())
        h, w = img.shape[:2]
        res = self.recognize(img, whole=False, quads=[q * np.float32([w, h])])
        with self.lock:
            page = self._editable(page_id)
            karten = page['karten']
            langs = Counter(c.get('sprache') for c in karten if c.get('sprache'))
            new = card_of(res[0], card.get('sprache') if card else (langs.most_common(1)[0][0] if langs else 'DE'))
            if card is None:
                karten.append(new)
                j = len(karten) - 1
            else:
                j = next((n for n, c in enumerate(karten) if c is card), None)
                if j is None:
                    raise Fehler('Diese Karte gibt es nicht mehr.')
                new.update(variante=card.get('variante', 'base'), zustand=card.get('zustand', ''))
                if nah:  # die Stelle im Foto der Seite bleibt
                    new.update(quad=card['quad'], nah=True, nahFoto=card['nahFoto'], nahQuad=new['quad'])
                else:
                    self._drop_nah(page_id, [card])
                if 'fach' in card:
                    new['fach'] = card['fach']
                karten[j] = new
            self._changed(page)
            return {'i': j}

    def set_slots(self, page_id, faecher):
        """PC: Karten im Raster verschoben oder getauscht -> je Karte ihr Fach (Reihe für Reihe ab 0). Ins Sheet geht
        das Fach nicht (nur der Ordner)."""
        with self.lock:
            page = self._editable(page_id)
            f = [int(x) for x in faecher]
            if (len(f) != len(page['karten']) or min(f, default=0) < 0 or max(f, default=0) >= MAX_FACH
                    or len(set(f)) != len(f)):
                raise Fehler('Die Anordnung passt nicht mehr zur Seite. Bitte die Seite neu öffnen.')
            for card, x in zip(page['karten'], f):
                card['fach'] = x
            page['aenderung'] = page.get('aenderung', 0) + 1  # ändert nichts am Abgleich: bleibt geprüft
            self.ab.save_seite(page)

    def delete_card(self, page_id, i):
        """PC: Rechteck löschen, z. B. eine Spiegelung, die der Scanner für eine Karte hielt"""
        with self.lock:
            page = self._editable(page_id)
            karten = page['karten']
            if not 0 <= int(i) < len(karten):
                raise Fehler('Diese Karte gibt es nicht mehr.')
            if any(c.get('nahLaeuft') for c in karten):
                raise Fehler('Einen Moment: Die Nahaufnahme wird noch erkannt.')
            self._drop_nah(page_id, [karten[int(i)]])
            del karten[int(i)]
            # Nahaufnahmen dieser Seite zielen auf eine Stelle in der Liste, die sich gerade verschoben hat
            self.anfragen[page['lauf']] = [a for a in self.anfragen.get(page['lauf'], [])
                                           if not (a['seite'] == page_id and a['art'] == 'nah')]
            self._changed(page)

    def _by_number(self, card, text):
        """Nummer eingeben: unter den Karten mit gleichem Bild die mit dieser Nummer"""
        num = vision.parse_number(text) or ({'num': str(text).strip(), 'total': None} if str(text).strip() else None)
        if not num:
            raise Fehler('Bitte die Nummer so eingeben, wie sie auf der Karte steht, z. B. 28/102.')
        hits = [i for i, c in enumerate(card['kandidaten']) if vision.num_match(c['localId'], num['num'])]
        if num.get('total'):
            hits = [i for i in hits if card['kandidaten'][i].get('official') == num['total']] or hits
        if not hits:
            raise Fehler('Keine Karte mit diesem Bild hat die Nummer %s. Mit dem Namen davor (z. B. Glurak %s) sucht der '
                         'Scanner bei tcgdex.' % (text, text))
        card.update(wahl=hits[0], eigene=None, unsicher=False, nummerEingabe=str(text).strip())
        best = card['kandidaten'][hits[0]]
        return '%s %s/%s aus %s' % (best['name'], best['localId'], best.get('official') or '?', best['setName'])

    def accept(self, page_id):
        with self.lock:
            page = self.ab.seiten.get(page_id)
            if not page or page['status'] not in ('bereit', 'fehler') or not page.get('karten') and page['status'] != 'bereit':
                raise Fehler('Diese Seite ist noch nicht bereit.')
            lauf = self.ab.laeufe[page['lauf']]
            if lauf['art'] == 'aktualisieren':
                page['status'] = 'geprueft'
                self.ab.save_seite(page)
                return
            if not self.tab:
                raise Fehler('Bitte zuerst oben mit Google anmelden und deine Sammlung wählen.')
            page.update(status='senden', fehler='')
            self.ab.save_seite(page)
        self.send.put(('seite', page_id))

    def discard(self, page_id):
        self.delete_page(page_id)

    def ask_phone(self, page_id, slot=None):
        """PC: Seite neu aufnehmen (slot None) oder Nahaufnahme einer Karte -> Anfrage ans Handy"""
        with self.lock:
            page = self.ab.seiten.get(page_id)
            if not page or page['status'] in ('senden', 'uebernommen'):
                raise Fehler('Diese Seite ist schon im Sheet.')
            lauf = self.ab.laeufe[page['lauf']]
            if lauf['status'] != 'offen':
                raise Fehler('Dieser Scan ist schon abgeschlossen.')
            if slot is not None and not 0 <= int(slot) < len(page.get('karten') or []):
                raise Fehler('Diese Karte gibt es nicht mehr.')
            if lauf['fertig']:  # das Handy war schon fertig: wieder öffnen, damit es die Anfrage sieht
                lauf['fertig'] = False
                self.ab.save_laeufe()
            text = ('Seite %d neu aufnehmen' % page['nr'] if slot is None
                    else 'Nahaufnahme: Karte %d von Seite %d' % (int(slot) + 1, page['nr']))
            req = {'id': ablage.new_id('a'), 'art': 'seite' if slot is None else 'nah', 'seite': page_id,
                   'karte': None if slot is None else int(slot), 'text': text}
            self.anfragen[lauf['id']] = [a for a in self.anfragen.get(lauf['id'], [])
                                         if not (a['seite'] == page_id and a['karte'] == req['karte'])] + [req]
            return req

    # ------------------------------------------------------------------
    # Ordner bearbeiten (#72): Seiten ansehen, neu fotografieren, einfügen, löschen
    # ------------------------------------------------------------------

    def _binder(self, binder_id):
        binder = self.ab.ordner.get(binder_id or '')
        if not binder:
            raise Fehler('Diesen Ordner gibt es nicht mehr.')
        return binder

    def _open_lauf(self, binder):
        return next((l for l in self.ab.laeufe.values() if l.get('ordner') == binder['id'] and l['status'] != 'abgeschlossen'),
                    None)

    def _edit_lauf(self, binder):
        """offene Aktualisierung „einzelne Seiten“ dieses Ordners, sonst eine neue"""
        lauf = self._open_lauf(binder)
        if lauf and lauf['status'] == 'senden':
            raise Fehler('Dieser Ordner geht gerade ins Sheet. Bitte einen Moment warten.')
        if lauf and (lauf['art'] != 'aktualisieren' or lauf.get('modus') != 'seiten'):
            raise Fehler('Für diesen Ordner läuft noch ein anderer Scan. Bitte ihn erst beenden oder abschließen.')
        if lauf:
            return lauf
        if not binder['seiten']:
            raise Fehler('Dieser Ordner hat noch keine gespeicherten Seiten.')
        return self.ab.laeufe[self.new_lauf('aktualisieren', ordner=binder['id'], modus='seiten')['id']]

    def _run_pages(self, lauf):
        return [self.ab.seiten[s] for s in lauf['seiten'] if s in self.ab.seiten and self.ab.seiten[s]['status'] != 'verworfen']

    def _binder_now(self, lauf, binder, done_only=True):
        """Seiten des Ordners, wie sie nach dem Abschluss wären, in ihrer Reihenfolge -> [Seite]. done_only: Fotos, die
        noch erkannt werden, zählen noch nicht (bis dahin gilt die alte Seite)"""
        pages = [p for p in self._run_pages(lauf) if not done_only or p['status'] not in ('erkennt', 'fehler')]
        return [self.ab.seiten[i] for i in plan.order(binder['seiten'], pages) if i in self.ab.seiten]

    def _warnings(self, lauf, binder, page):
        """Neues Foto gegen den Ordner: Karten der alten Seite, die fehlen, und Karten, die noch auf einer anderen Seite
        stehen -> (fehlend [{id, karte, stand}], {Stelle der Karte: {seite, nr, nein}})"""
        if (lauf['art'] != 'aktualisieren' or lauf.get('modus') != 'seiten' or not binder or page.get('loeschen')
                or page['status'] in ('erkennt', 'fehler', 'verworfen')):
            return [], {}
        before = Counter(x for s in binder['seiten'] if s in self.ab.seiten for x in plan.ids_of(self.ab.seiten[s]))
        now = [p for p in self._binder_now(lauf, binder) if not p.get('loeschen')]
        after = Counter(x for p in now for x in plan.ids_of(p))
        nr = {p['id']: n + 1 for n, p in enumerate(q for q in self._binder_now(lauf, binder, False) if not q.get('loeschen'))}
        old_page = self.ab.seiten.get(page.get('ersetzt') or '')
        old = Counter(plan.ids_of(old_page)) if old_page else Counter()
        mine = Counter(plan.ids_of(page))
        fehlend, seen = [], set()
        for c in (old_page or {}).get('karten') or []:
            k = plan.chosen(c)
            if not k or k['id'] in seen or old[k['id']] <= mine[k['id']]:
                continue
            seen.add(k['id'])
            stand = ('gefunden' if after[k['id']] >= before[k['id']] else
                     'entfernt' if k['id'] in (page.get('fehlendOk') or []) else 'offen')
            fehlend.append({'id': k['id'], 'karte': k, 'sprache': c.get('sprache') or 'DE', 'stand': stand})
        moved = {}
        for i, c in enumerate(page['karten']):
            k = plan.chosen(c)
            if not k or mine[k['id']] <= old[k['id']] or after[k['id']] <= before[k['id']]:
                continue
            other = next((p for p in now if p['id'] != page['id'] and k['id'] in plan.ids_of(p)), None)
            if other:
                there = next(c2 for c2 in other['karten'] if (plan.chosen(c2) or {}).get('id') == k['id'])
                moved[i] = {'seite': other['id'], 'nr': nr.get(other['id']), 'nein': bool(c.get('nichtVerschoben')),
                            'quad': there.get('quad'), 'breite': other.get('breite'), 'hoehe': other.get('hoehe'),
                            'foto': other.get('foto', 0),
                            'gespeichert': other['id'] if other['lauf'] != lauf['id'] else other.get('ersetzt')}
        return fehlend, moved

    def take_from_other(self, page_id, i):
        """PC, Warnung „verschoben?“, Ja: Karte i dieses Fotos steht nicht mehr auf der anderen Seite. Ist das eine
        gespeicherte Seite, bekommt sie im Scan eine Fassung ohne die Karte (dasselbe Foto, die Karte weggelassen), die
        sie beim Abschluss ersetzt -> {'seite': geänderte Seite}"""
        with self.lock:
            page = self._editable(page_id)
            lauf = self.ab.laeufe[page['lauf']]
            binder = self.ab.ordner.get(lauf.get('ordner') or '')
            moved = self._warnings(lauf, binder, page)[1].get(int(i))
            if not moved:
                raise Fehler('Diese Karte steht auf keiner anderen Seite (mehr).')
            card_id = plan.chosen(page['karten'][int(i)])['id']
            other = self.ab.seiten[moved['seite']]
            if other['lauf'] != lauf['id']:
                other = self._copy_page(lauf, binder, other)
            elif other['status'] not in ('bereit', 'geprueft', 'fehler'):
                raise Fehler('Die andere Seite lässt sich gerade nicht ändern.')
            c = next(c for c in other['karten'] if (plan.chosen(c) or {}).get('id') == card_id)
            c['weg'] = True
            other['aenderung'] = other.get('aenderung', 0) + 1
            self.ab.save_seite(other)
            return {'seite': other['id']}

    def _copy_page(self, lauf, binder, old):
        """Fassung einer gespeicherten Seite im Scan, mit ihrem Foto und ihren Karten: ersetzt sie beim Abschluss"""
        page = {k: copy.deepcopy(old[k]) for k in ('karten', 'breite', 'hoehe', 'schaerfe', 'unscharf', 'foto') if k in old}
        page.update(id=ablage.new_id('s'), lauf=lauf['id'], ordner=binder['id'], nr=0, status='geprueft',
                    zeit=ablage.now(), aenderung=0, ersetzt=old['id'], ersetztFest=True, doppelt=None, kopie=old['id'])
        for kind in [''] + [c['nahFoto'] for c in page['karten'] if c.get('nahFoto')]:
            try:
                shutil.copyfile(self.ab.foto(old['id'], kind), self.ab.foto(page['id'], kind))
            except OSError:
                pass
        lauf['seiten'].append(page['id'])
        self.ab.save_seite(page)
        self.ab.save_laeufe()
        self.anfragen[lauf['id']] = [a for a in self.anfragen.get(lauf['id'], []) if a.get('ersetzt') != old['id']]
        return page

    def set_missing_ok(self, page_id, card_id, ok=True):
        """PC: eine fehlende Karte wurde aus dem Ordner genommen („Karte entfernt“), die Warnung ist erledigt"""
        with self.lock:
            page = self._editable(page_id)
            done = set(page.get('fehlendOk') or [])
            (done.add if ok else done.discard)(str(card_id))
            page['fehlendOk'] = sorted(done)
            page['aenderung'] = page.get('aenderung', 0) + 1
            self.ab.save_seite(page)

    def binder_view(self, binder_id):
        """PC: Seiten eines Ordners in der Reihenfolge nach dem Abschluss, mit dem, was der offene Scan an ihnen ändert"""
        with self.lock:
            binder = self._binder(binder_id)
            lauf = self._open_lauf(binder)
            edit = lauf if lauf and lauf.get('modus') == 'seiten' else None
            reqs = self.anfragen.get(edit['id'], []) if edit else []
            pages = self._run_pages(edit) if edit else []
            waiting = {a['ersetzt'] for a in reqs if a.get('ersetzt')}
            fake = [{'id': a['id'], 'nach': a['nach'], 'anfrage': a} for a in reqs if 'nach' in a]
            items = {p['id']: p for p in pages + fake}
            sheet = {r['id']: r for r in self.bestand or []}
            out, n = [], 0
            for sid in plan.order(binder['seiten'], pages + fake):
                p = items.get(sid) or self.ab.seiten.get(sid)
                if not p:
                    continue
                if p.get('anfrage'):
                    e = {'art': 'wartet', 'anker': p['nach'], 'text': p['anfrage']['text']}
                elif p.get('loeschen'):
                    e = {'art': 'geloescht', 'anker': p['ersetzt'], 'foto': p['ersetzt'],
                         'altNr': binder['seiten'].index(p['ersetzt']) + 1 if p['ersetzt'] in binder['seiten'] else None,
                         'karten': len(self.ab.seiten.get(p['ersetzt'], {}).get('karten') or [])}
                elif p.get('kopie'):
                    e = {'art': 'kopie', 'anker': p['ersetzt'], 'alt': p['ersetzt'], 'foto': sid, 'status': p['status'],
                         'karten': len(plan.ids_of(p))}
                elif sid in items:
                    e = {'art': 'ersetzt' if p.get('ersetzt') else 'neu', 'anker': p.get('ersetzt') or sid,
                         'foto': sid, 'status': p['status'], 'karten': len(p.get('karten') or [])}
                else:
                    e = {'art': 'gespeichert', 'anker': sid, 'foto': sid, 'karten': len(p.get('karten') or []),
                         'wartet': sid in waiting}
                if e['art'] != 'geloescht':
                    n += 1
                    e['nr'] = n
                if e['art'] not in ('wartet', 'geloescht'):  # für die Infos unter der Seite: Namen wie im Sheet (deutsch)
                    e['liste'] = [{'id': c['id'], 'localId': c.get('localId', ''),
                                   'name': sheet.get(c['id'], {}).get('name') or c.get('name', ''),
                                   'setName': sheet.get(c['id'], {}).get('setName') or c.get('setName', '')}
                                  for c in map(plan.chosen, p.get('karten') or []) if c]
                out.append(dict(e, id=sid))
            return {'id': binder['id'], 'name': binder['name'], 'ort': binder.get('ort', ''), 'faecher': binder['faecher'],
                    'lauf': lauf['id'] if lauf else None, 'anderer': bool(lauf) and not edit, 'seiten': out}

    def binder_action(self, binder_id, aktion, seite=''):
        """PC, Ordneransicht: 'foto' (gespeicherte Seite neu fotografieren), 'einfuegen' (neue Seite hinter seite, ''
        am Anfang), 'loeschen' (gespeicherte Seite), 'abbrechen' (Anfrage ans Handy, seite = ihre ID)"""
        with self.lock:
            binder = self._binder(binder_id)
            if aktion == 'abbrechen':
                lauf = self._open_lauf(binder)
                if lauf:
                    self.anfragen[lauf['id']] = [a for a in self.anfragen.get(lauf['id'], []) if a['id'] != seite]
                return {}
            if aktion not in ('foto', 'einfuegen', 'loeschen'):
                raise Fehler('Unbekannte Aktion.')
            open_ = self._open_lauf(binder)  # einfügen geht auch hinter einer neuen Seite des offenen Scans
            new = {p['id'] for p in self._run_pages(open_) if not p.get('ersetzt')} if open_ else set()
            known = seite in binder['seiten'] or (aktion == 'einfuegen' and seite in new)
            if (seite or aktion != 'einfuegen') and not known:
                raise Fehler('Diese Seite gibt es im Ordner nicht (mehr). Bitte die Ansicht neu öffnen.')
            lauf = self._edit_lauf(binder)
            nr = (binder['seiten'].index(seite) + 1 if seite in binder['seiten'] else
                  next((e['nr'] for e in self.binder_view(binder_id)['seiten'] if e['id'] == seite), 0) if seite else 0)
            cur = next((p for p in self._run_pages(lauf) if aktion != 'einfuegen' and p.get('ersetzt') == seite), None)
            if aktion == 'loeschen' and cur and cur.get('kopie'):
                self.delete_page(cur['id'])
                cur = None
            if aktion == 'loeschen':
                if cur and not cur.get('loeschen'):
                    raise Fehler('Für Seite %d gibt es schon ein neues Foto. Verwirf erst das, wenn die Seite weg soll.' % nr)
                if not cur:
                    page = {'id': ablage.new_id('s'), 'lauf': lauf['id'], 'ordner': binder['id'], 'nr': 0,
                            'status': 'geprueft', 'karten': [], 'zeit': ablage.now(), 'aenderung': 0, 'ersetzt': seite,
                            'ersetztFest': True, 'doppelt': None, 'loeschen': True}
                    lauf['seiten'].append(page['id'])
                    self.ab.save_seite(page)
                    self.ab.save_laeufe()
                    self.anfragen[lauf['id']] = [a for a in self.anfragen.get(lauf['id'], []) if a.get('ersetzt') != seite]
                return {'lauf': lauf['id']}
            if cur and cur.get('kopie'):  # neues Foto statt der Fassung ohne verschobene Karte
                self.delete_page(cur['id'])
                cur = None
            if cur:
                if cur.get('loeschen'):
                    raise Fehler('Seite %d ist zum Löschen vorgemerkt. Nimm das erst zurück.' % nr)
                return dict(self.ask_phone(cur['id']), lauf=lauf['id'])
            req = {'id': ablage.new_id('a'), 'art': 'seite', 'seite': '', 'karte': None}
            if aktion == 'foto':
                req.update(ersetzt=seite, text='Seite %d neu fotografieren' % nr)
            else:
                req.update(nach=seite, text='Neue Seite hinter Seite %d einfügen' % nr if nr else 'Neue Seite am Anfang einfügen')
            if lauf['fertig']:  # das Handy war schon fertig: wieder öffnen, damit es die Anfrage sieht
                lauf['fertig'] = False
                self.ab.save_laeufe()
            self.anfragen[lauf['id']] = [a for a in self.anfragen.get(lauf['id'], [])
                                         if not (aktion == 'foto' and a.get('ersetzt') == seite)] + [req]
            return dict(req, lauf=lauf['id'])

    def binder_reorder(self, binder_id, ids):
        """PC, Ordneransicht: Seiten in diese Reihenfolge gezogen (die IDs der Ansicht, gelöschte eingeschlossen). Die
        gespeicherten Seiten bekommen sofort die neue Reihenfolge (das Sheet kennt keine Seiten), neue Seiten des offenen
        Scans stehen danach hinter ihrem Vorgänger -> Ordneransicht"""
        with self.lock:
            binder = self._binder(binder_id)
            view = self.binder_view(binder_id)
            if view['anderer']:
                raise Fehler('Für diesen Ordner läuft gerade ein anderer Scan. Sortieren geht, wenn er abgeschlossen ist.')
            entries = {e['id']: e for e in view['seiten']}
            if any(e['art'] == 'wartet' for e in entries.values()):
                raise Fehler('Erst die neue Seite am Handy fotografieren oder die Anfrage abbrechen, dann sortieren.')
            if sorted(map(str, ids or [])) != sorted(entries):
                raise Fehler('Die Ansicht ist nicht mehr aktuell. Bitte den Ordner neu öffnen.')
            stored, prev = [], ''
            for i in ids:
                e = entries[i]
                if e['art'] == 'neu':
                    page = self.ab.seiten[i]
                    if page.get('nach') != prev:
                        page['nach'] = prev
                        self.ab.save_seite(page)
                    prev = i
                else:  # gespeicherte Seite, auch mit neuem Foto, Fassung oder zum Löschen vorgemerkt
                    stored.append(e['anker'])
                    prev = e['anker']
            if stored != binder['seiten']:
                binder.update(seiten=stored, geaendert=ablage.now())
                self.ab.save_ordner()
            return self.binder_view(binder_id)

    def _sending(self, binder):
        return any(l.get('ordner') == binder['id'] and l['status'] == 'senden' for l in self.ab.laeufe.values()) or any(
            p.get('ordner') == binder['id'] and p['status'] == 'senden' for p in self.ab.seiten.values())

    def binder_delete_info(self, binder_id):
        """PC: was „Ordner löschen“ trifft -> {name, seiten, karten: Stücke im Sheet, fotos: Fotos des offenen Scans}"""
        with self.lock:
            fresh = self.bestand is not None and time.time() - self.bestand_zeit < BESTAND_FRISCH
        bestand = self.bestand if fresh else self._need_sheet()
        with self.lock:
            binder = self._binder(binder_id)
            lauf = self._open_lauf(binder)
            return {'name': binder['name'], 'seiten': len(binder['seiten']),
                    'karten': sum(map(len, plan.units(bestand, binder['name']).values())),
                    'fotos': sum(1 for p in self._run_pages(lauf) if self._counts(p) and p['status'] != 'uebernommen')
                    if lauf else None}

    def binder_delete(self, binder_id, wahl, name=''):
        """PC: Ordner löschen. wahl 'ohneOrdner': seine Karten bleiben ohne Ordner in der Sammlung; 'entfernen': jedes
        Stück mit diesem Ordner kommt aus der Sammlung, nur mit dem eingetippten Namen. Danach sind seine Scans (auch ein
        offener), Seiten und Fotos vom PC gelöscht und der Name ist frei -> {meldung, karten}"""
        if wahl not in ('ohneOrdner', 'entfernen'):
            raise Fehler('Bitte wählen, was mit den Karten passiert.')
        with self.lock:
            binder = self._binder(binder_id)
            if wahl == 'entfernen' and ' '.join(str(name or '').split()).casefold() != binder['name'].casefold():
                raise Fehler('Zum Löschen der Karten bitte den Namen des Ordners genau eintippen.')
            if self._sending(binder):
                raise Fehler('Gerade geht etwas aus diesem Ordner ins Sheet. Bitte kurz warten.')
        bestand = self._need_sheet()
        with self.lock:
            binder = self._binder(binder_id)
            ops = [{'op': wahl, 'eid': eid} for eids in plan.units(bestand, binder['name']).values() for eid in eids]
        # alle oder keiner; ein neuer Versuch plant mit frischer Sammlung, was schon ohne Ordner oder weg ist, fehlt dann
        # shortcut: übernimmt jemand in einem zweiten Tab während des Löschens eine Seite dieses Ordners, merkt das hier
        # nichts; eine Sperre lohnt erst, wenn der PC Seiten einmal von selbst übernimmt
        res = self.sheet_call('seite', rid=ablage.new_id('w'), ops=ops) if ops else {}
        with self.lock:
            if res.get('rows') is not None:
                self.bestand, self.bestand_zeit = res['rows'], time.time()
            for lauf in [l for l in self.ab.laeufe.values() if l.get('ordner') == binder_id]:
                self.ab.laeufe.pop(lauf['id'])
                self.anfragen.pop(lauf['id'], None)
                for sid in lauf['seiten']:
                    self.ab.remove_seite(sid)
            for sid in [p['id'] for p in self.ab.seiten.values() if p.get('ordner') == binder_id]:
                self.ab.remove_seite(sid)
            self.ab.ordner.pop(binder_id, None)
            self.ab.save_ordner()
            self.ab.save_laeufe()
        return {'meldung': res.get('meldung', ''), 'karten': len(ops)}

    def closing(self, lauf_id):
        """PC: was der Abschluss einer Aktualisierung ändert -> {neu: [...], fehlend: [...], offen: Seiten ungeprüft}"""
        with self.lock:
            lauf = self._lauf(lauf_id)
            binder = self.ab.ordner[lauf['ordner']]
            keep, pages = self._update_parts(lauf, binder)
            ops, infos, missing = plan.plan_update(binder['name'], keep, pages, self.bestand or [], lauf['zuordnen'])
            rows = {r['eid']: r for r in self.bestand or []}
            neu = []
            for p in pages:
                for i, c in enumerate(p['karten']):
                    info = infos.get((p['id'], i), {})
                    if info.get('aktion') in ('neu', 'zuordnen'):
                        neu.append({'seite': p['nr'], 'karte': plan.chosen(c), 'aktion': info['aktion']})
            return {'neu': neu, 'fehlend': [dict(rows.get(eid, {}), eid=eid, n=n) for n, eid in enumerate(missing)],
                    'offen': sum(1 for p in pages if p['status'] == 'bereit'), 'wahl': lauf.get('wahl', 'behalten'),
                    'einzeln': lauf.get('einzeln', {}), 'fertig': lauf['fertig']}

    def close(self, lauf_id, wahl='behalten', einzeln=None, fehlend=None):
        """PC: Aktualisierung abschließen (alle Seiten geprüft) -> geht im Hintergrund ins Sheet. fehlend: die Eintrag-IDs
        der fehlenden Stücke, wie sie die PC-Seite zeigte (closing); einzeln zählt nach ihrer Stelle in dieser Liste"""
        with self.lock:
            lauf = self._lauf(lauf_id)
            if lauf['art'] != 'aktualisieren':
                raise Fehler('Nur eine Aktualisierung wird abgeschlossen.')
            if fehlend is None:  # PC-Seite von vor 1.3.2, noch offen im Browser
                raise Fehler('Bitte die PC-Seite neu laden (F5) und den Abschluss noch einmal öffnen.')
            binder = self.ab.ordner[lauf['ordner']]
            if any(p['status'] in ('bereit', 'erkennt') for p in self._update_parts(lauf, binder)[1]):
                raise Fehler('Bitte erst alle Seiten prüfen.')
            if not self.tab:
                raise Fehler('Bitte zuerst oben mit Google anmelden und deine Sammlung wählen.')
            lauf.update(status='senden', wahl='entfernen' if wahl == 'entfernen' else 'behalten',
                        einzeln={str(k): v for k, v in (einzeln or {}).items()}, fehlend=[str(e) for e in fehlend],
                        fehler='', fertig=True)
            self.ab.save_laeufe()
            self.anfragen.pop(lauf_id, None)
        self.send.put(('lauf', lauf_id))

    def close_simple(self, lauf_id):
        """PC: neuen Ordner oder lose Karten beenden (alles übernommen oder verworfen)"""
        with self.lock:
            lauf = self._lauf(lauf_id)
            pages = [self.ab.seiten[s] for s in lauf['seiten'] if s in self.ab.seiten]
            if any(p['status'] in ('erkennt', 'bereit', 'senden', 'fehler') for p in pages):
                raise Fehler('Bitte erst alle Seiten übernehmen oder verwerfen.')
            lauf.update(status='abgeschlossen', fertig=True)
            self.ab.save_laeufe()
            self.anfragen.pop(lauf_id, None)

    # ------------------------------------------------------------------
    # Ins Sheet
    # ------------------------------------------------------------------

    def _send_job(self, kind, ident):
        try:
            if kind == 'seite':
                self._send_page(ident)
            else:
                self._send_lauf(ident)
        except (Fehler, tabelle.Fehler) as e:
            with self.lock:
                if kind == 'seite':
                    page = self.ab.seiten.get(ident)
                    if page:
                        page.update(status='fehler', fehler=str(e))
                        self.ab.save_seite(page)
                else:
                    lauf = self.ab.laeufe.get(ident)
                    if lauf:
                        lauf.update(status='offen', fehler=str(e))
                        self.ab.save_laeufe()

    def _send_page(self, page_id):
        # jede Runde zum Sheet kostet Sekunden: die Sammlung aus der letzten Antwort nehmen, solange sie frisch ist (#86)
        with self.lock:
            bestand = self.bestand if time.time() - self.bestand_zeit < BESTAND_FRISCH else None
        while True:
            if bestand is None:
                bestand = self._need_sheet()
                frisch = True
            else:
                frisch = False
            with self.lock:
                page = self.ab.seiten[page_id]
                lauf = self.ab.laeufe[page['lauf']]
                binder = self.ab.ordner.get(lauf.get('ordner') or '')
                ops, _ = plan.plan_page(page, binder['name'] if binder else '', bestand, lauf['zuordnen'])
                page['ops'] = ops
                self.ab.save_seite(page)
            # rid: kam die Antwort nicht an, obwohl das Sheet fertig war, übernimmt ein zweiter Versuch nichts doppelt
            try:
                res = self.tab.call('seite', rid=page_id, ops=ops) if ops else {}
                break
            except tabelle.Fehler as e:
                # das Sheet prüft jeden Vorgang gegen die Sammlung: lehnt es ab, mit frischer Sammlung neu planen
                if frisch or tabelle.VERALTET not in str(e):
                    raise
                bestand = None
        with self.lock:
            if res.get('rows') is not None:
                self.bestand, self.bestand_zeit = res['rows'], time.time()
            page.update(status='uebernommen', fehler='', meldung=res.get('meldung', ''))
            self.ab.save_seite(page)
            if binder and page_id not in binder['seiten']:
                at = sum(1 for s in binder['seiten'] if self.ab.seiten.get(s, {}).get('nr', 0) < page['nr']
                         and self.ab.seiten.get(s, {}).get('lauf') == page['lauf'])
                before = [s for s in binder['seiten'] if self.ab.seiten.get(s, {}).get('lauf') != page['lauf']]
                mine = [s for s in binder['seiten'] if self.ab.seiten.get(s, {}).get('lauf') == page['lauf']]
                mine.insert(at, page_id)
                binder['seiten'] = before + mine
                self.ab.save_ordner()

    def _send_lauf(self, lauf_id):
        bestand = self._need_sheet()
        with self.lock:
            lauf = self.ab.laeufe[lauf_id]
            binder = self.ab.ordner[lauf['ordner']]
            keep, pages = self._update_parts(lauf, binder)
            ops, _, missing = plan.plan_update(binder['name'], keep, pages, bestand, lauf['zuordnen'])
            seen = lauf.get('fehlend')  # None: vor 1.3.2 abgeschlossen
            if missing and seen is not None and missing != seen:
                # sonst träfe die Wahl einer Karte (nach ihrer Stelle in der Liste) eine andere Karte
                raise Fehler('Die Sammlung hat sich geändert, seit du den Abschluss geöffnet hast. Bitte „Abschluss …“ '
                             'neu öffnen und prüfen.')
            ops += plan.missing_ops(missing, lauf['wahl'], lauf.get('einzeln'))
        res = self.tab.call('seite', rid=lauf_id, ops=ops) if ops else {}
        with self.lock:
            if res.get('rows') is not None:
                self.bestand, self.bestand_zeit = res['rows'], time.time()
            if lauf['modus'] == 'ganz':
                binder['seiten'] = [p['id'] for p in pages]
            else:
                gone = {p['id'] for p in pages if p.get('loeschen')}
                binder['seiten'] = [s for s in plan.order(binder['seiten'], pages) if s not in gone]
            for p in pages:
                p['status'] = 'uebernommen'
                self.ab.save_seite(p)
            binder['geaendert'] = ablage.now()
            lauf.update(status='abgeschlossen', meldung=res.get('meldung', ''))
            self.ab.save_ordner()
            self.ab.save_laeufe()


# ----------------------------------------------------------------------
# Programm
# ----------------------------------------------------------------------

def load_recognizer(folder, say=print):
    """Kartendaten holen und laden -> recognize(img, whole, quads=None)"""
    from . import build_index
    daten.ensure(folder, say=say)
    say('Lade Bildmodell und Vergleichsdatenbank …')
    embed = vision.Dino(os.path.join(folder, daten.MODEL))
    index = build_index.load(os.path.join(folder, daten.INDEX))
    reader = vision.NumberReader()

    def recognize(img, whole, quads=None):
        return vision.scan(img, index, embed, reader, top=30, whole=whole, read_lang=reader.lang, quads=quads,
                           vector=True)
    recognize.similar = lambda vektor, ids: vision.similarity(index, vektor, ids)
    return recognize, len(index['meta'])


def main(argv):
    from . import web
    folder = daten.DATA
    print('Kartenscanner (Pokémon-Sammlung)')
    print('Daten: %s' % folder)
    scanner = Scanner(folder)
    try:
        srv = web.serve(scanner, folder)
    except OSError as e:  # meist läuft der Kartenscanner schon: dann seine Seite zeigen
        print('Der Kartenscanner läuft schon oder Port %d/%d ist belegt (%s).' % (web.PC_PORT, web.PHONE_PORT, e))
        if '--ohne-browser' not in argv:
            import webbrowser
            webbrowser.open('http://127.0.0.1:%d/' % web.PC_PORT)
            input('Enter drücken zum Schließen.')
        return 1
    print('PC-Seite: %s' % srv['pc'])
    print('Handy: QR-Code auf der PC-Seite scannen, oder %s öffnen' % srv['handy'])
    print('Das Fenster offen lassen, solange du scannst. Schließen beendet den Kartenscanner.')
    scanner.start()

    def load():
        try:
            rec, n = load_recognizer(folder)
            scanner.recognize = rec
            scanner.status = '%s Karten' % format(n, ',').replace(',', '.')
            scanner.ready.set()
            print('Bereit: %d Karten in der Vergleichsdatenbank.' % n)
        except daten.Missing as e:
            scanner.status = 'Keine Kartendaten: %s. Bitte Internetverbindung prüfen und neu starten.' % e
            print(scanner.status)
    threading.Thread(target=load, daemon=True).start()
    if '--ohne-browser' not in argv:
        import webbrowser
        webbrowser.open(srv['pc'])
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

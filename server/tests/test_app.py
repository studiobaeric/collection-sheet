"""Tests des Kartenscanners am PC (#70): Ablauf neuer Ordner, Aktualisierung, lose Karten, Abgleich mit dem Sheet
(plan), Sprache, Zertifikate, Verbindung zum Sheet und Webserver. Die Erkennung ist hier gestellt (FakeRecognizer),
das Sheet ein Modell im Speicher (FakeSheet), das die Vorgänge so ausführt wie Code.gs (scannerApi_)."""
import http.client
import json
import os
import ssl
import sys
import threading
import time

import cv2
import numpy as np
import pytest
import requests
from cryptography import x509

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from scanner import app, plan, tabelle, vision, web, zert  # noqa: E402



def card(i, name=None, set_id='sv1'):
    return {'id': '%s-%d' % (set_id, i), 'name': name or 'Karte %d' % i, 'localId': str(i), 'setId': set_id,
            'setName': 'Karmesin', 'official': 198, 'image': 'https://assets.tcgdex.net/en/sv/%s/%d' % (set_id, i)}


def row(eid, i, count=1, ordner='', variant='base', cond='', lang='DE'):
    return {'eid': eid, 'id': 'sv1-%d' % i, 'name': 'Karte %d' % i, 'variant': variant, 'cond': cond, 'lang': lang,
            'version': '', 'count': count, 'ordner': ordner}


class FakeSheet:
    """Das Sheet im Speicher. Ein Stück, das den Ordner wechselt, wandert in die Zeile mit gleichen Angaben."""

    def __init__(self, rows=()):
        self.rows = [dict(r) for r in rows]
        self.n = 100
        self.rids = set()
        self.calls = []

    def __call__(self, refresh, datei):  # als connect für den Scanner
        assert refresh and datei
        return self

    def call(self, aktion, timeout=120, **d):
        self.calls.append((aktion, d))
        if aktion == 'hallo':
            return {'ok': True, 'tabelle': 'Testsammlung'}
        if aktion == 'bestand':
            return {'ok': True, 'rows': self.bestand()}
        assert aktion == 'seite'
        if d['rid'] not in self.rids:
            self.rids.add(d['rid'])
            for op in d['ops']:
                self.apply(op)
        return {'ok': True, 'rows': self.bestand(), 'meldung': '%d Änderungen' % len(d['ops'])}

    def bestand(self):
        return [dict(r) for r in self.rows if r['count'] > 0]

    def _put(self, like, ordner):
        key = ('id', 'variant', 'cond', 'lang', 'version')
        for r in self.rows:
            if all(r[k] == like[k] for k in key) and r['ordner'] == ordner:
                r['count'] += 1
                return
        self.n += 1
        self.rows.append(dict(like, eid='e%d' % self.n, count=1, ordner=ordner))

    def apply(self, op):
        if op['op'] == 'neu':
            i = int(op['id'].split('-')[1])
            return self._put(dict(row('', i), variant=op['variant'], cond=op['cond'], lang=op['lang'], id=op['id']),
                             op['ordner'])
        r = next(r for r in self.rows if r['eid'] == op['eid'])
        assert r['count'] > 0, op
        r['count'] -= 1
        if op['op'] == 'zuordnen':
            assert not r['ordner']
            self._put(r, op['ordner'])
        elif op['op'] == 'ohneOrdner':
            self._put(r, '')

    def count(self, i, ordner=None):
        return sum(r['count'] for r in self.rows if r['id'] == 'sv1-%d' % i and (ordner is None or r['ordner'] == ordner))


class FakeRecognizer:
    """Statt Bildvergleich: je Foto die nächste Kartenliste aus `pages` (Liste von Listen von Kartennummern).
    Mit quads (von Hand gezogene Rechtecke, Pixel) gehört die n-te Karte zum n-ten Rechteck."""

    def __init__(self):
        self.pages = []

    def __call__(self, img, whole, quads=None):
        ids = self.pages.pop(0)
        h, w = img.shape[:2]
        out = []
        for n, i in enumerate(ids):
            x = (n % 3) / 3
            quad = ([[x, 0], [x + 0.3, 0], [x + 0.3, 0.3], [x, 0.3]] if quads is None
                    else (np.float64(quads[n]) / [w, h]).round(4).tolist())
            out.append({'crop': '', 'quad': quad, 'number': '%d/198' % i,
                        'candidates': [dict(card(i), score=0.9, numberMatch=True),
                                       dict(card(i, set_id='sv2'), score=0.8, numberMatch=False)], 'lang': 'DE',
                        'vektor': 'v%d' % i})
        return out

    def similar(self, vektor, ids):
        """wie vision.similarity: nur ids aus dem Index (sv1-…), die eigene Karte am ähnlichsten"""
        return {i: 0.5 if i == 'sv1-' + vektor[1:] else 0.25 for i in ids if i.startswith('sv1-')}


JPEG = cv2.imencode('.jpg', np.full((120, 90, 3), 128, np.uint8))[1].tobytes()


def run_jobs(s):
    """Erkennung und Versand ohne Hintergrund-Fäden, in Reihenfolge"""
    while not (s.todo.empty() and s.send.empty()):
        while not s.todo.empty():
            s._recognize_job(*s.todo.get())
        while not s.send.empty():
            s._send_job(*s.send.get())


@pytest.fixture
def setup(tmp_path):
    sheet = FakeSheet()
    rec = FakeRecognizer()
    s = app.Scanner(str(tmp_path), recognize=rec, connect=sheet)
    s.set_google('refresh-tok', 'datei-1')
    s.refresh()
    return s, sheet, rec


def shoot(s, rec, lauf, *pages):
    """Seiten fotografieren und erkennen -> Seiten-IDs"""
    out = []
    for ids in pages:
        rec.pages.append(list(ids))
        out.append(s.photo(lauf, JPEG)['seite'])
    run_jobs(s)
    return out


def close(s, lauf, wahl='behalten', einzeln=None):
    """Abschluss wie die PC-Seite: mit der Liste der fehlenden Stücke, die sie gerade zeigt"""
    s.close(lauf, wahl, einzeln, [f['eid'] for f in s.closing(lauf)['fehlend']])


def new_binder(s, rec, name, *pages, zuordnen=True):
    lauf = s.new_lauf('neu', name=name, ort='Regal', faecher=9, zuordnen=zuordnen)['id']
    ids = shoot(s, rec, lauf, *pages)
    for p in ids:
        s.accept(p)
    run_jobs(s)
    s.finish(lauf)
    s.close_simple(lauf)
    return lauf, ids


# ----------------------------------------------------------------------
# plan
# ----------------------------------------------------------------------

def test_match_needs_two_shared_cards_and_skips_taken_pages():
    stored = [('a', [1, 2, 3, 4]), ('b', [5, 6, 7, 8]), ('c', [9])]
    assert plan.match([1, 2, 30, 40], stored) == 'a'
    assert plan.match([1, 50, 60], stored) is None          # eine gleiche Karte reicht bei großen Seiten nicht
    assert plan.match([9, 70], stored) == 'c'                # bei kleinen Seiten schon
    assert plan.match([5, 6, 1, 2, 3], stored) == 'a'        # die meisten gleichen
    assert plan.match([5, 6, 1, 2, 3], stored, taken={'a'}) == 'b'


def test_plan_page_assigns_copies_without_binder_first():
    bestand = [row('e1', 1, 2), row('e2', 2, 1, ordner='Alt'), row('e3', 3, 1, cond='NM'), row('e4', 3, 1, lang='EN')]
    page = {'karten': [{'kandidaten': [card(1)]}, {'kandidaten': [card(1)]}, {'kandidaten': [card(1)]},
                       {'kandidaten': [card(2)]}, {'kandidaten': [card(3)], 'exemplar': 'e4'},
                       {'kandidaten': [card(4)], 'weg': True}]}
    ops, infos = plan.plan_page(page, 'Neu', bestand, True)
    assert [o['op'] for o in ops] == ['zuordnen', 'zuordnen', 'neu', 'neu', 'zuordnen']
    assert ops[0]['eid'] == ops[1]['eid'] == 'e1'            # zwei Stücke derselben Zeile
    assert ops[3]['id'] == 'sv1-2'                           # Karte 2 liegt schon in einem anderen Ordner
    assert ops[4]['eid'] == 'e4' and len(infos[4]['auswahl']) == 2   # zwei verschiedene passen: der Nutzer wählt
    assert infos[5] == {'aktion': 'weg'}
    assert [o['op'] for o in plan.plan_page(page, 'Neu', bestand, False)[0]] == ['neu'] * 5
    assert plan.plan_page(page, 'Neu', bestand, True, reserved=['e1', 'e1'])[0][0]['op'] == 'neu'


def test_plan_update_counts_moved_cards_as_present():
    bestand = [row('e1', 1, 1, 'B'), row('e2', 2, 2, 'B'), row('e3', 3, 1, 'B'), row('e4', 4, 1)]
    pages = [{'id': 'p1', 'karten': [{'kandidaten': [card(2)]}, {'kandidaten': [card(1)]}]},   # 1 und 2 vertauscht
             {'id': 'p2', 'karten': [{'kandidaten': [card(4)]}, {'kandidaten': [card(5)]}]}]
    ops, infos, missing = plan.plan_update('B', [['sv1-2']], pages, bestand, True)
    assert infos[('p1', 0)] == {'aktion': 'vorhanden'} and infos[('p1', 1)] == {'aktion': 'vorhanden'}
    assert [(o['op'], o.get('eid'), o.get('id')) for o in ops] == [('zuordnen', 'e4', None), ('neu', None, 'sv1-5')]
    assert missing == ['e3']                                 # Karte 3 ist auf keiner Seite mehr
    assert plan.missing_ops(['e3', 'e2'], 'behalten', {'1': 'entfernen'}) == [
        {'op': 'ohneOrdner', 'eid': 'e3'}, {'op': 'entfernen', 'eid': 'e2'}]


# ----------------------------------------------------------------------
# Sprache
# ----------------------------------------------------------------------

@pytest.mark.parametrize('text, lang', [
    ('Wirf eine Münze. Bei Kopf ... Schwäche Resistenz Rückzug', 'DE'),
    ('Ruckxug Schwache Gegners aktives Pokemon', 'DE'),             # verlesen
    ('Flip a coin. If heads, ... Weakness Resistance Retreat', 'EN'),
    ('Lancez une pièce. Faiblesse Résistance Retraite', 'FR'),
    ('コインを1回投げオモテなら 弱点 抵抗力 にげる', 'JP'),
    ('弱点 抵抗力 撤退 这只宝可梦 对手', 'ZH'),
    ('약점 저항력 후퇴 코인을 1번 던져서', 'KO'),
    ('120 HP', ''),
])
def test_guess_lang(text, lang):
    assert vision.guess_lang(text) == lang


# ----------------------------------------------------------------------
# Abläufe
# ----------------------------------------------------------------------

def test_new_binder_assigns_cards_and_keeps_the_page_order(setup):
    s, sheet, rec = setup
    sheet.rows = [row('e1', 1, 1, variant='reverse'), row('e2', 2, 1, ordner='Andere')]
    s.refresh()
    lauf = s.new_lauf('neu', name='  Mein   Ordner ', ort='Regal oben', faecher=9)
    assert lauf['ordner'] == 'Mein Ordner'
    with pytest.raises(app.Fehler):
        s.new_lauf('neu', name='mein ordner')               # Namen sind eindeutig
    with pytest.raises(app.Fehler):
        s.new_lauf('neu', name='andere')                     # auch gegen Ordner, die nur im Sheet stehen
    p1, p2 = shoot(s, rec, lauf['id'], [1, 2, 3], [3, 4])
    detail = s.page_detail(p1)
    assert [k['info']['aktion'] for k in detail['karten']] == ['zuordnen', 'neu', 'neu']
    assert detail['karten'][0]['info']['exemplar']['variant'] == 'reverse'
    s.change_card(p1, 2, {'weg': True})
    s.change_card(p1, 1, {'variante': 'cosmic'})            # Cosmic Holo (#88)
    s.change_card(p2, 1, {'wahl': 1, 'variante': 'reverse', 'zustand': 'NM', 'sprache': 'EN'})
    s.accept(p2)                                             # die zweite Seite zuerst
    s.accept(p1)
    run_jobs(s)
    assert s.ab.seiten[p1]['status'] == s.ab.seiten[p2]['status'] == 'uebernommen'
    assert sheet.count(1, 'Mein Ordner') == 1 and sheet.count(1) == 1       # zugeordnet, nicht neu
    assert sheet.count(2, 'Mein Ordner') == 1 and sheet.count(2, 'Andere') == 1
    assert sheet.count(3, 'Mein Ordner') == 1                               # Karte 3 auf Seite 1 weggelassen
    assert [r['variant'] for r in sheet.rows if r['id'] == 'sv1-2' and r['ordner'] == 'Mein Ordner'] == ['cosmic']
    assert [r for r in sheet.rows if r['id'] == 'sv2-4'][0]['cond'] == 'NM'
    binder = s.ab.ordner[s.ab.laeufe[lauf['id']]['ordner']]
    assert binder['seiten'] == [p1, p2] and binder['ort'] == 'Regal oben'
    with pytest.raises(app.Fehler):
        s.photo(lauf['id'], JPEG, seite=p1)                 # schon im Sheet: nicht neu aufnehmen
    s.close_simple(lauf['id'])
    assert s.pc_state()['laeufe'] == []


def test_sending_twice_does_not_add_twice(setup):
    s, sheet, rec = setup
    lauf = s.new_lauf('neu', name='A')['id']
    (p,) = shoot(s, rec, lauf, [1, 2])
    s.accept(p)
    real = sheet.call

    def lost_answer(aktion, **d):  # das Sheet schreibt, die Antwort kommt nicht an
        res = real(aktion, **d)
        if aktion == 'seite':
            raise tabelle.Fehler('Das Sheet ist nicht erreichbar (ReadTimeout).')
        return res
    sheet.call = lost_answer
    run_jobs(s)
    assert s.ab.seiten[p]['status'] == 'fehler'
    sheet.call = real
    s.accept(p)
    run_jobs(s)
    assert s.ab.seiten[p]['status'] == 'uebernommen' and sheet.count(1) == 1 and sheet.count(2) == 1


def test_pages_reuse_the_last_answer_and_replan_when_the_collection_changed(setup):
    """#86: Pro Seite nur eine Runde zum Sheet (die Sammlung aus der letzten Antwort). Lehnt das Sheet ab, weil ein
    Vorgang nicht mehr zur Sammlung passt, holt der Scanner sie frisch und plant die Seite neu."""
    s, sheet, rec = setup
    sheet.rows = [row('e1', 1, 1), row('e2', 2, 1)]
    s.refresh()
    lauf = s.new_lauf('neu', name='C', faecher=9)['id']
    p1, p2, p3 = shoot(s, rec, lauf, [1, 3], [2, 4], [5])
    real, asked = sheet.call, []

    def strict(aktion, **d):  # wie scannerApply_: passt ein Vorgang nicht mehr, ändert sich nichts
        asked.append(aktion)
        live = {r['eid'] for r in sheet.rows if r['count'] > 0}
        if aktion == 'seite' and any(o['op'] != 'neu' and o['eid'] not in live for o in d['ops']):
            raise tabelle.Fehler(tabelle.VERALTET + '. Bitte am PC noch einmal übernehmen.')
        return real(aktion, **d)
    sheet.call = strict
    s.accept(p1)
    run_jobs(s)
    assert asked == ['seite'] and sheet.count(1, 'C') == 1 and sheet.count(1) == 1    # Karte 1 zugeordnet
    next(r for r in sheet.rows if r['eid'] == 'e2')['count'] = 0                       # Karte 2 inzwischen entfernt
    asked.clear()
    s.accept(p2)
    run_jobs(s)
    assert asked == ['seite', 'bestand', 'seite'] and s.ab.seiten[p2]['status'] == 'uebernommen'
    assert sheet.count(2, 'C') == 1 and sheet.count(4, 'C') == 1                       # Karte 2 neu statt zugeordnet
    asked.clear()
    s.bestand_zeit -= app.BESTAND_FRISCH                                               # lange nichts vom Sheet gehört
    s.accept(p3)
    run_jobs(s)
    assert asked == ['bestand', 'seite'] and sheet.count(5, 'C') == 1


def test_update_single_pages_finds_the_page_and_lists_missing_cards(setup):
    s, sheet, rec = setup
    lauf, (p1, p2) = new_binder(s, rec, 'B', [1, 2, 3], [4, 5, 6])
    assert sheet.count(5, 'B') == 1
    up = s.new_lauf('aktualisieren', ordner=s.ab.laeufe[lauf]['ordner'], modus='seiten')
    assert up['modus'] == 'seiten'
    (n1,) = shoot(s, rec, up['id'], [4, 6, 7])              # Seite 2: Karte 5 raus, Karte 7 neu
    status = s.lauf_status(up['id'])
    assert status['seitenListe'][0]['ersetztNr'] == 2 and status['nichtFotografiert'] == []
    s.accept(n1)
    assert s.ab.seiten[n1]['status'] == 'geprueft' and sheet.count(7) == 0   # erst beim Abschluss ins Sheet
    closing = s.closing(up['id'])
    assert [c['karte']['id'] for c in closing['neu']] == ['sv1-7']
    assert [f['id'] for f in closing['fehlend']] == ['sv1-5']
    close(s, up['id'], 'behalten')
    run_jobs(s)
    assert sheet.count(5, '') == 1 and sheet.count(5, 'B') == 0 and sheet.count(7, 'B') == 1
    binder = s.ab.ordner[s.ab.laeufe[lauf]['ordner']]
    assert binder['seiten'] == [p1, n1]
    assert s.ab.laeufe[up['id']]['status'] == 'abgeschlossen'


def test_closing_stops_when_the_collection_changed_meanwhile(setup):
    """Die Wahl je fehlender Karte zählt nach ihrer Stelle in der Liste: Ändert sich die Sammlung zwischen Anzeige und
    Versand, träfe sie sonst eine andere Karte (Audit 2026-12-09)"""
    s, sheet, rec = setup
    lauf, _ = new_binder(s, rec, 'B', [1, 2, 3], [4, 5, 6, 8])
    up = s.new_lauf('aktualisieren', ordner=s.ab.laeufe[lauf]['ordner'], modus='seiten')['id']
    (n1,) = shoot(s, rec, up, [4, 8, 7])                     # Seite 2: Karten 5 und 6 fehlen, 7 ist neu
    s.accept(n1)
    shown = s.closing(up)['fehlend']
    assert [f['id'] for f in shown] == ['sv1-5', 'sv1-6']
    with pytest.raises(app.Fehler, match='neu laden'):
        s.close(up, 'behalten', {'0': 'entfernen'})          # PC-Seite von vor 1.3.2
    next(r for r in sheet.rows if r['id'] == 'sv1-5')['count'] = 0   # Karte 5 inzwischen in der Tabelle entfernt
    s.close(up, 'behalten', {'0': 'entfernen'}, [f['eid'] for f in shown])   # Karte 5 entfernen
    run_jobs(s)
    assert s.ab.laeufe[up]['status'] == 'offen' and 'geändert' in s.ab.laeufe[up]['fehler']
    assert sheet.count(6, 'B') == 1 and sheet.count(7) == 0  # nichts geändert, Karte 6 nicht statt Karte 5 entfernt
    assert [f['id'] for f in s.closing(up)['fehlend']] == ['sv1-6']   # neu geöffnet: der neue Stand
    close(s, up)
    run_jobs(s)
    assert s.ab.laeufe[up]['status'] == 'abgeschlossen' and sheet.count(6, '') == 1 and sheet.count(7, 'B') == 1


def test_update_whole_binder_moves_cards_between_pages(setup):
    s, sheet, rec = setup
    lauf, _ = new_binder(s, rec, 'B', [1, 2, 3], [4, 5, 6])
    up = s.new_lauf('aktualisieren', ordner=s.ab.laeufe[lauf]['ordner'], modus='ganz')
    (n1,) = shoot(s, rec, up['id'], [1, 2, 4, 5])
    status = s.lauf_status(up['id'])
    assert [m['nr'] for m in status['nichtFotografiert']] == [2]    # Seite 2 fehlt noch
    (n2,) = shoot(s, rec, up['id'], [3, 6, 6])
    s.accept(n1)
    with pytest.raises(app.Fehler):
        close(s, up['id'])                                   # Seite 2 ist noch nicht geprüft
    s.accept(n2)
    closing = s.closing(up['id'])
    assert [c['karte']['id'] for c in closing['neu']] == ['sv1-6'] and closing['fehlend'] == []
    close(s, up['id'], 'entfernen')
    run_jobs(s)
    assert sheet.count(6, 'B') == 2 and sheet.count(4, 'B') == 1
    assert s.ab.ordner[s.ab.laeufe[lauf]['ordner']]['seiten'] == [n1, n2]


def test_update_whole_binder_removes_what_is_not_photographed(setup):
    s, sheet, rec = setup
    lauf, _ = new_binder(s, rec, 'B', [1, 2], [3, 4])
    up = s.new_lauf('aktualisieren', ordner=s.ab.laeufe[lauf]['ordner'], modus='ganz')
    (n1,) = shoot(s, rec, up['id'], [1, 2])
    s.accept(n1)
    closing = s.closing(up['id'])
    missing = [f['id'] for f in closing['fehlend']]
    assert missing == ['sv1-3', 'sv1-4']
    close(s, up['id'], 'behalten', {str(missing.index('sv1-4')): 'entfernen'})
    run_jobs(s)
    assert sheet.count(3, '') == 1 and sheet.count(4) == 0


def test_binder_only_in_the_sheet_can_be_updated(setup):
    s, sheet, rec = setup
    sheet.rows = [row('e1', 1, 1, 'Vom alten PC'), row('e2', 2, 1, 'Vom alten PC')]
    s.refresh()
    info = s.start_info()
    assert info['nurSheet'] == ['Vom alten PC']
    up = s.new_lauf('aktualisieren', ordner='Vom alten PC', modus='seiten', faecher=4)
    assert up['modus'] == 'ganz'                             # ohne gespeicherte Seiten nur der ganze Ordner
    (n1,) = shoot(s, rec, up['id'], [1, 3])
    s.accept(n1)
    close(s, up['id'])
    run_jobs(s)
    assert sheet.count(2, '') == 1 and sheet.count(3, 'Vom alten PC') == 1
    assert s.start_info()['nurSheet'] == []


def test_loose_cards_and_retake_and_close_up(setup):
    s, sheet, rec = setup
    lauf = s.new_lauf('lose')['id']
    (p,) = shoot(s, rec, lauf, [1, 2])
    req = s.ask_phone(p, 1)
    assert s.lauf_status(lauf)['anfragen'][0]['text'] == 'Nahaufnahme: Karte 2 von Seite 1'
    rec.pages.append([9])
    s.photo(lauf, JPEG, seite=p, nah=1, anfrage=req['id'])
    run_jobs(s)
    assert s.lauf_status(lauf)['anfragen'] == []
    karten = s.page_detail(p)['karten']
    assert karten[1]['gewaehlt']['id'] == 'sv1-9' and karten[1]['quad'] == [[1 / 3, 0], [1 / 3 + 0.3, 0], [1 / 3 + 0.3, 0.3], [1 / 3, 0.3]]
    rec.pages.append([1, 3])
    v = s.ab.seiten[p]['foto']
    s.photo(lauf, JPEG, seite=p)                             # Seite neu aufnehmen
    assert s.ab.seiten[p]['foto'] == v + 1 and not os.path.exists(s.ab.foto(p))   # bis zur Erkennung das neue Rohfoto
    run_jobs(s)
    assert s.ab.seiten[p]['foto'] == v + 2
    assert [k['gewaehlt']['id'] for k in s.page_detail(p)['karten']] == ['sv1-1', 'sv1-3']
    msg = s.change_card(p, 1, {'nummer': '3/198'})['meldung']
    assert 'Karte 3' in msg
    with pytest.raises(app.Fehler):
        s.change_card(p, 1, {'nummer': '77'})
    s.accept(p)
    run_jobs(s)
    assert sheet.count(1, '') == 1 and sheet.count(3, '') == 1


def close_up(s, rec, lauf, page, i, card_id):
    """Nahaufnahme der Karte i, erkannt als card_id -> die Karte danach"""
    req = s.ask_phone(page, i)
    rec.pages.append([card_id])
    s.photo(lauf, JPEG, seite=page, nah=i, anfrage=req['id'])
    run_jobs(s)
    return s.ab.seiten[page]['karten'][i]


def test_close_up_keeps_its_photo_and_its_corners_can_be_moved(setup):
    """1.3.2: Die Nahaufnahme bleibt gespeichert; am PC lassen sich die Ecken der Karte darin anpassen"""
    s, sheet, rec = setup
    lauf = s.new_lauf('lose')['id']
    (p,) = shoot(s, rec, lauf, [1, 2])
    s.change_card(p, 1, {'variante': 'reverse'})
    k = close_up(s, rec, lauf, p, 1, 9)
    assert k['nah'] and k['nahQuad'] == [[0, 0], [0.3, 0], [0.3, 0.3], [0, 0.3]] and os.path.exists(s.ab.foto(p, k['nahFoto']))
    assert not os.path.exists(s.ab.foto(p, 'nah1'))           # die hochgeladene Datei ist weg
    q = [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]]
    rec.pages.append([7])
    assert s.set_quad(p, 1, q, nah=True) == {'i': 1}
    k2 = s.ab.seiten[p]['karten'][1]
    assert plan.chosen(k2)['id'] == 'sv1-7' and k2['nahQuad'] == q and k2['quad'] == k['quad']   # im Foto der Seite bleibt sie
    assert k2['nah'] and k2['nahFoto'] == k['nahFoto'] and k2['variante'] == 'reverse'
    with pytest.raises(app.Fehler, match='keine Nahaufnahme'):
        s.set_quad(p, 0, q, nah=True)
    k3 = close_up(s, rec, lauf, p, 1, 8)                      # noch einmal: die erste Nahaufnahme ist weg
    assert k3['nahFoto'] != k['nahFoto'] and not os.path.exists(s.ab.foto(p, k['nahFoto']))
    rec.pages.append([5])
    s.set_quad(p, 1, [[0.4, 0.1], [0.6, 0.1], [0.6, 0.4], [0.4, 0.4]])   # im Foto der Seite neu: ohne Nahaufnahme
    assert 'nahFoto' not in s.ab.seiten[p]['karten'][1] and not os.path.exists(s.ab.foto(p, k3['nahFoto']))
    k4 = close_up(s, rec, lauf, p, 0, 6)
    s.delete_card(p, 0)
    assert not os.path.exists(s.ab.foto(p, k4['nahFoto']))
    k5 = close_up(s, rec, lauf, p, 0, 4)
    s.delete_page(p)
    assert not os.path.exists(s.ab.foto(p, k5['nahFoto']))


def test_close_up_never_hangs(tmp_path):
    """Nach einem Neustart geht die Nahaufnahme weiter; fehlt ihr Foto oder ist die Seite schon im Sheet,
    bleibt die Karte, wie sie war, und „Nahaufnahme wird erkannt …“ verschwindet"""
    sheet, rec = FakeSheet(), FakeRecognizer()
    s = app.Scanner(str(tmp_path), recognize=rec, connect=sheet)
    s.set_google('refresh-tok', 'datei-1')
    lauf = s.new_lauf('lose')['id']
    (p,) = shoot(s, rec, lauf, [1, 2])
    for i in (0, 1):
        s.photo(lauf, JPEG, seite=p, nah=i, anfrage=s.ask_phone(p, i)['id'])
    os.remove(s.ab.foto(p, 'nah1'))
    rec.pages.append([9])
    s2 = app.Scanner(str(tmp_path), recognize=rec, connect=sheet)   # Neustart vor der Erkennung
    run_jobs(s2)
    k0, k1 = s2.ab.seiten[p]['karten']
    assert plan.chosen(k0)['id'] == 'sv1-9' and k0['nah'] and 'nahLaeuft' not in k0
    assert plan.chosen(k1)['id'] == 'sv1-2' and 'nahLaeuft' not in k1
    s2.delete_card(p, 1)
    (p2,) = shoot(s2, rec, lauf, [3])
    s2.photo(lauf, JPEG, seite=p2, nah=0, anfrage=s2.ask_phone(p2, 0)['id'])
    s2.accept(p2)                                                    # übernommen, bevor die Nahaufnahme erkannt ist
    rec.pages.append([8])
    run_jobs(s2)
    k = s2.ab.seiten[p2]['karten'][0]
    assert s2.ab.seiten[p2]['status'] == 'uebernommen' and plan.chosen(k)['id'] == 'sv1-3' and 'nahLaeuft' not in k


def test_phone_sees_requests_from_every_scan(setup):
    s, sheet, rec = setup
    a = s.new_lauf('lose')['id']
    b = s.new_lauf('neu', name='B')['id']
    (p,) = shoot(s, rec, a, [1, 2])
    s.finish(a)                                              # Handy hat „Fertig“ gedrückt
    assert s.phone_requests() == {'anfragen': []}
    req = s.ask_phone(p, 1)
    assert s.ab.laeufe[a]['fertig'] is False
    (r,) = s.phone_requests()['anfragen']                    # das Handy öffnet dafür die Kamera in diesem Scan
    assert r['id'] == req['id'] and r['lauf']['id'] == a and r['lauf']['art'] == 'lose'
    assert [x['id'] for x in s.lauf_status(b)['andere']] == [req['id']] and s.lauf_status(a)['andere'] == []
    with pytest.raises(app.Fehler):
        s.ask_phone(p, 2)                                    # Karte 3 gibt es nicht
    with pytest.raises(app.Fehler, match='nicht mehr'):
        s.photo(a, JPEG, seite=p, nah=1, anfrage='a-alt')     # Nahaufnahme ohne gültige Anfrage


def test_rectangles_can_be_moved_added_and_deleted(setup):
    s, sheet, rec = setup
    lauf = s.new_lauf('neu', name='R')['id']
    (p,) = shoot(s, rec, lauf, [1, 2, 3])
    s.change_card(p, 1, {'variante': 'reverse', 'zustand': 'NM'})
    quad = [[0.4, 0.1], [0.6, 0.1], [0.6, 0.4], [0.4, 0.4]]
    rec.pages.append([7])
    assert s.set_quad(p, 1, quad) == {'i': 1}               # verschoben: neu erkannt, Variante und Zustand bleiben
    k = s.page_detail(p)['karten'][1]
    assert k['gewaehlt']['id'] == 'sv1-7' and (k['variante'], k['zustand']) == ('reverse', 'NM') and k['quad'] == quad
    rec.pages.append([8])
    assert s.set_quad(p, None, [[0, 0.5], [0.3, 0.5], [0.3, 0.9], [0, 0.9]]) == {'i': 3}   # neu aufgezogen
    with pytest.raises(app.Fehler, match='zu klein'):
        s.set_quad(p, None, [[0, 0], [0.01, 0], [0.01, 0.01], [0, 0.01]])
    req = s.ask_phone(p, 3)
    s.delete_card(p, 0)                                      # z. B. eine Spiegelung
    assert [k['gewaehlt']['id'] for k in s.page_detail(p)['karten']] == ['sv1-7', 'sv1-3', 'sv1-8']
    with pytest.raises(app.Fehler, match='nicht mehr'):     # die Nahaufnahme zielte auf eine verschobene Stelle
        s.photo(lauf, JPEG, seite=p, nah=3, anfrage=req['id'])
    with pytest.raises(app.Fehler):
        s.delete_card(p, 3)
    s.accept(p)
    run_jobs(s)
    assert [sheet.count(i) for i in (1, 2, 3, 7, 8)] == [0, 0, 1, 1, 1]
    assert [r['variant'] for r in sheet.rows if r['id'] == 'sv1-7'] == ['reverse']
    with pytest.raises(app.Fehler):
        s.delete_card(p, 0)                                  # schon im Sheet


def test_search_hits_get_the_similarity_of_the_card(setup):
    """PC-Suche (#77): Werte aus dem Bildvektor der Karte, der auf dem PC bleibt; ohne Vektor (vor 1.3.1 erkannt) keine"""
    s, sheet, rec = setup
    lauf = s.new_lauf('neu', name='S')['id']
    (p,) = shoot(s, rec, lauf, [1, 2])
    assert s.similar(p, 1, ['sv1-2', 'sv1-5', 'xy-1']) == {'werte': {'sv1-2': 0.5, 'sv1-5': 0.25}}
    assert len(s.similar(p, 1, ['sv1-%d' % n for n in range(900)])['werte']) == 900   # viele Treffer: „Mehr anzeigen“
    assert all('vektor' not in k for k in s.page_detail(p)['karten'])
    del s.ab.seiten[p]['karten'][0]['vektor']               # Seite, die 1.3.0 erkannt hat
    assert s.similar(p, 0, ['sv1-1']) == {'werte': {}}
    assert s.similar(p, 5, ['sv1-1']) == {'werte': {}}      # diese Karte gibt es nicht (mehr)
    rec.pages.append([7])
    s.set_quad(p, 0, [[0.4, 0.1], [0.6, 0.1], [0.6, 0.4], [0.4, 0.4]])
    assert s.similar(p, 0, ['sv1-7']) == {'werte': {'sv1-7': 0.5}}   # neu erkannt: wieder mit Vektor


def test_own_card_and_typed_number_say_whether_the_number_fits(setup):
    """Raster (#100): eine selbst gesuchte Karte vergleicht ihre Nummer mit der gelesenen; eine neue Wahl löscht die eingetippte"""
    s, sheet, rec = setup
    lauf = s.new_lauf('neu', name='N')['id']
    (p,) = shoot(s, rec, lauf, [136])                       # gelesen: 136/198
    karte = lambda: s.page_detail(p)['karten'][0]
    own = lambda nr: s.change_card(p, 0, {'eigene': {'id': 'xy-' + nr, 'name': 'Karte', 'localId': nr}})
    own('136')
    assert karte()['gewaehlt']['numberMatch'] is True
    own('137')
    assert karte()['gewaehlt']['numberMatch'] is False
    s.change_card(p, 0, {'nummer': '136'})
    assert karte()['nummerEingabe'] == '136' and karte()['gewaehlt']['id'] == 'sv1-136'
    s.change_card(p, 0, {'wahl': 1})
    assert karte()['nummerEingabe'] == ''
    s.change_card(p, 0, {'nummer': '136'})
    own('137')
    assert karte()['nummerEingabe'] == ''


def test_cards_move_in_the_grid(setup):
    s, sheet, rec = setup
    lauf = s.new_lauf('neu', name='G')['id']
    (p,) = shoot(s, rec, lauf, [1, 2, 3])
    s.change_card(p, 0, {'zustand': 'NM'})
    s.accept(p)
    with pytest.raises(app.Fehler):
        s.set_slots(p, [0, 1, 2])                            # schon im Sheet
    (p,) = shoot(s, rec, lauf, [1, 2, 3])
    s.set_slots(p, [2, 4, 0])                                # Karte 1 ins dritte Fach, Karte 2 ins fünfte
    assert [k['fach'] for k in s.page_detail(p)['karten']] == [2, 4, 0]
    for bad in ([0, 0, 1], [0, 1], [0, 1, -1], [0, 1, app.MAX_FACH]):
        with pytest.raises(app.Fehler):
            s.set_slots(p, bad)
    rec.pages.append([7])
    s.set_quad(p, 0, [[0.4, 0.1], [0.6, 0.1], [0.6, 0.4], [0.4, 0.4]])
    assert s.page_detail(p)['karten'][0]['fach'] == 2       # neu erkannt: bleibt in seinem Fach
    req = s.ask_phone(p, 1)
    rec.pages.append([9])
    s.photo(lauf, JPEG, seite=p, nah=1, anfrage=req['id'])
    run_jobs(s)
    assert s.page_detail(p)['karten'][1]['fach'] == 4       # Nahaufnahme: bleibt in ihrem Fach
    s.accept(p)
    run_jobs(s)
    assert [sheet.count(i, 'G') for i in (7, 9, 3)] == [1, 1, 2]   # verschobene Karten kommen alle ins Sheet


def test_duplicate_photo_and_deleted_page(setup):
    s, sheet, rec = setup
    lauf = s.new_lauf('neu', name='D')['id']
    a, b, c = shoot(s, rec, lauf, [1, 2, 3], [1, 2, 3], [4])
    assert s.ab.seiten[b]['doppelt'] == a
    s.delete_page(b)
    assert [p['nr'] for p in s.lauf_status(lauf)['seitenListe']] == [1, 2]
    assert s.ab.seiten[c]['nr'] == 2


def test_duplicate_pages_are_rechecked_and_can_both_stay(setup):
    """#78: Die spätere Seite zeigt auf die frühere; nach Verwerfen, Ändern und „beide behalten“ neu geprüft"""
    s, sheet, rec = setup
    lauf = s.new_lauf('neu', name='D')['id']
    a, b, c = shoot(s, rec, lauf, [1, 2, 3], [5, 6], [1, 2, 3])
    doppelt = lambda: [p['doppelt'] for p in s.lauf_status(lauf)['seitenListe']]   # noqa: E731
    assert doppelt() == [None, None, a]
    s.keep_both(c, a)                                        # verschiedene Seiten: Warnung weg, bleibt weg
    assert doppelt() == [None, None, None]
    s.change_card(c, 0, {'variante': 'reverse'})
    assert doppelt() == [None, None, None]
    (d,) = shoot(s, rec, lauf, [1, 2, 3])                    # noch ein Foto davon: doppelt zur ersten
    assert doppelt() == [None, None, None, a]
    s.delete_page(a)                                         # die erste verworfen: c und d sind jetzt das Paar
    assert doppelt() == [None, None, c]
    s.change_card(d, 0, {'eigene': {'id': 'sv1-9', 'name': 'Karte 9'}})
    s.change_card(d, 1, {'eigene': {'id': 'sv1-8', 'name': 'Karte 8'}})
    assert doppelt() == [None, None, None]                   # nur noch eine gleiche Karte
    with pytest.raises(app.Fehler):
        s.keep_both(b, 'gibt-es-nicht')


def test_blurry_preview_and_photo_are_flagged(setup, monkeypatch):
    """#74: Der PC misst die Schärfe der Karten. Unscharfe Vorschau: Das Handy löst nicht selbst aus. Unscharfes Foto:
    Hinweis am Handy und am PC. Die Schwellen kommen von echten Fotos, die Testkarten haben viel weniger Schrift."""
    from test_scanner import NUMBERS, binder_page, card_image
    s, sheet, rec = setup
    monkeypatch.setattr(app, 'SHARP_PHOTO', 3.0)
    monkeypatch.setattr(app, 'SHARP_PREVIEW', 1.5)
    page = binder_page([card_image(i, NUMBERS[i]) for i in range(9)])[0]
    blurry = cv2.GaussianBlur(page, (0, 0), 6)

    def jpg(img):
        return cv2.imencode('.jpg', img)[1].tobytes()
    sharp, blur = s.preview(jpg(app.shrink(page, 640))), s.preview(jpg(app.shrink(blurry, 640)))
    assert len(sharp['umrisse']) == len(blur['umrisse']) == 9
    assert not sharp['unscharf'] and blur['unscharf'] and blur['schaerfe'] < sharp['schaerfe']
    assert s.preview(JPEG) == {'umrisse': [], 'schaerfe': None, 'unscharf': False}   # ohne Karte nichts zu messen
    lauf = s.new_lauf('lose')['id']
    rec.pages += [[1], [2]]
    a, b = s.photo(lauf, jpg(page)), s.photo(lauf, jpg(blurry))
    assert not a['unscharf'] and b['unscharf']
    run_jobs(s)
    assert s.page_detail(b['seite'])['unscharf'] and not s.page_detail(a['seite'])['unscharf']
    rec.pages.append([3])
    s.photo(lauf, jpg(page), seite=b['seite'])                                    # neu aufgenommen, jetzt scharf
    assert not s.page_detail(b['seite'])['unscharf']


def test_restart_continues_recognition_and_sending(tmp_path):
    sheet, rec = FakeSheet(), FakeRecognizer()
    s = app.Scanner(str(tmp_path), recognize=rec, connect=sheet)
    s.set_google('refresh-tok', 'datei-1')
    lauf = s.new_lauf('neu', name='R')['id']
    rec.pages.append([1])
    p = s.photo(lauf, JPEG)['seite']
    s2 = app.Scanner(str(tmp_path), recognize=rec, connect=sheet)   # Neustart vor der Erkennung
    run_jobs(s2)
    assert s2.ab.seiten[p]['status'] == 'bereit' and s2.tab is not None
    s2.accept(p)
    s3 = app.Scanner(str(tmp_path), recognize=rec, connect=sheet)   # Neustart vor dem Versand
    run_jobs(s3)
    assert s3.ab.seiten[p]['status'] == 'uebernommen' and sheet.count(1, 'R') == 1


# ----------------------------------------------------------------------
# Sheet-Verbindung
# ----------------------------------------------------------------------

class Resp:
    def __init__(self, data, status=200):
        self.data, self.status_code = data, status
        self.text = data if isinstance(data, str) else ''

    def json(self):
        if isinstance(self.data, str):
            raise ValueError('kein JSON')
        return self.data


class FakeGoogle:
    """Token-Stelle und Sheets-API im Speicher; answer(Anfrage) beantwortet wie das Sheet (None: noch nicht)"""

    def __init__(self, answer):
        self.rows, self.answer, self.log = [], answer, []

    def post(self, url, data=None, json=None, params=None, headers=None, timeout=None):
        self.log.append(('post', url, data or json))
        if url == tabelle.TOKEN:
            if data.get('refresh_token') == 'kaputt' or data.get('code') == 'kaputt':
                return Resp({'error': 'invalid_grant'}, 400)
            return Resp({'access_token': 'AT', 'expires_in': 3600, 'refresh_token': 'RT'})
        assert url.endswith('/values/Kartenscanner-Eingang%21A%3AF:append') and headers['Authorization'] == 'Bearer AT'
        assert params == {'valueInputOption': 'RAW', 'insertDataOption': 'INSERT_ROWS'}
        self.rows += json['values']
        return Resp({})

    def get(self, url, params=None, headers=None, timeout=None):
        self.log.append(('get', url, None))
        reqs = {}
        for r in self.rows:
            if r[1] == 'anfrage':
                reqs.setdefault(r[0], []).append(r)
        for rid, parts in reqs.items():
            if any(r[0] == rid and r[1] == 'antwort' for r in self.rows):
                continue
            res = self.answer(__import__('json').loads(''.join(p[5][1:] for p in sorted(parts, key=lambda p: p[2]))))
            if res is not None:
                text = __import__('json').dumps(res)
                self.rows += [[rid, 'antwort', i + 1, 2, 0, '~' + t] for i, t in enumerate([text[:5], text[5:]])]
        cols = 4 if url.endswith('A%3AD') else 6
        return Resp({'values': [r[:cols] for r in self.rows]})


def test_tabelle_mailbox(monkeypatch):
    monkeypatch.setenv('KARTENSCANNER_GOOGLE_ID', 'cid')
    monkeypatch.setenv('KARTENSCANNER_GOOGLE_SECRET', 'sec')
    monkeypatch.setattr(tabelle, 'STUECK', 10)
    g = FakeGoogle(lambda req: {'ok': True, 'echo': req})
    t = tabelle.Tabelle('RT0', 'datei-1', http=g, sleep=lambda x: None)
    res = t.call('seite', rid='abc', ops=[{'op': 'neu', 'id': 'sv1-1'}])
    assert res['echo'] == {'rid': 'abc', 'ops': [{'op': 'neu', 'id': 'sv1-1'}], 'aktion': 'seite'}
    sent = [r for r in g.rows if r[1] == 'anfrage']
    assert len(sent) > 3 and all(r[5].startswith('~') and r[3] == len(sent) for r in sent)   # in Stücken, immer Text
    assert sum(1 for x in g.log if x[1] == tabelle.TOKEN) == 1                               # Token wird wiederverwendet
    t.call('hallo')
    assert sum(1 for x in g.log if x[1] == tabelle.TOKEN) == 1
    g.answer = lambda req: {'ok': False, 'fehler': 'Die Sammlung hat sich geändert.'}
    with pytest.raises(tabelle.Fehler, match='geändert'):
        t.call('seite')
    g.answer = lambda req: None                                                             # das Sheet antwortet nie
    clock = iter(range(0, 10 ** 6, 30))
    monkeypatch.setattr(tabelle.time, 'time', lambda: next(clock))
    pauses = []
    t.sleep = pauses.append
    with pytest.raises(tabelle.Fehler, match='nicht geantwortet'):
        t.call('hallo')
    assert t.wartend == 0
    assert pauses[0] == 1.0 and max(pauses) == tabelle.NACHSEHEN                            # höchstens 2 s bis zum Nachsehen (#86)
    t2 = tabelle.Tabelle('kaputt', 'datei-1', http=g, sleep=lambda x: None)
    with pytest.raises(tabelle.Fehler, match='neu anmelden'):
        t2.call('hallo')


def test_tabelle_old_sheet_and_no_access(monkeypatch):
    monkeypatch.setenv('KARTENSCANNER_GOOGLE_ID', 'cid')
    monkeypatch.setenv('KARTENSCANNER_GOOGLE_SECRET', 'sec')
    g = FakeGoogle(lambda req: {'ok': True})
    t = tabelle.Tabelle('RT0', 'datei-1', http=g, sleep=lambda x: None)
    for status, text, match in ((400, 'Unable to parse range: Kartenscanner-Eingang!A:F', 'Karten erfassen'),
                                (404, 'not found', 'Andere Tabelle'), (500, 'x', 'HTTP 500')):
        g.post = lambda url, *a, s=status, x=text, **k: Resp({'access_token': 'AT'}) if url == tabelle.TOKEN else Resp(x, s)
        t._token = None
        with pytest.raises(tabelle.Fehler, match=match):
            t.call('hallo')

    def down(*a, **k):
        raise requests.ConnectionError('weg')
    g.post = down
    t._token = None
    with pytest.raises(tabelle.Fehler, match='nicht erreichbar'):
        t.call('hallo')


def test_anmeldung(monkeypatch):
    monkeypatch.setenv('KARTENSCANNER_GOOGLE_ID', 'cid')
    monkeypatch.setenv('KARTENSCANNER_GOOGLE_SECRET', 'sec')
    g = FakeGoogle(None)
    a = tabelle.Anmeldung('http://127.0.0.1:8770/google', post=g.post)
    url = a.start()
    q = {k: v[0] for k, v in __import__('urllib.parse').parse.parse_qs(url.split('?', 1)[1]).items()}
    assert url.startswith(tabelle.AUTH) and q['scope'] == tabelle.SCOPE and q['trigger_onepick'] == 'true'
    assert q['mimetypes'] == tabelle.SHEET_MIME and q['code_challenge_method'] == 'S256' and q['prompt'] == 'consent'
    with pytest.raises(tabelle.Fehler, match='abgelaufen'):
        a.fertig({'state': 'fremd', 'code': 'c', 'picked_file_ids': 'x'})
    assert a.fertig({'state': q['state'], 'code': 'c', 'picked_file_ids': 'datei-9'}) == ('RT', 'datei-9')
    token_call = [x for x in g.log if x[1] == tabelle.TOKEN][-1][2]
    assert token_call['code_verifier'] and token_call['redirect_uri'] == 'http://127.0.0.1:8770/google'
    with pytest.raises(tabelle.Fehler, match='abgelaufen'):                    # nur einmal einlösbar
        a.fertig({'state': q['state'], 'code': 'c', 'picked_file_ids': 'datei-9'})
    q2 = {k: v[0] for k, v in __import__('urllib.parse').parse.parse_qs(a.start().split('?', 1)[1]).items()}
    with pytest.raises(tabelle.Fehler, match='Keine Tabelle'):
        a.fertig({'state': q2['state'], 'code': 'c'})
    monkeypatch.delenv('KARTENSCANNER_GOOGLE_ID')
    monkeypatch.setattr(tabelle, 'CLIENT_FILE', '/gibt/es/nicht.json')
    with pytest.raises(tabelle.Fehler, match='ohne Google-Zugang'):
        a.start()
    assert tabelle.entschluesseln(tabelle.verschluesseln('geheim')) == 'geheim'


def test_google_callback_does_not_wait_for_sheet(tmp_path):
    """#91: antwortet die neu gewählte Tabelle nicht (z. B. noch keine Auslöser), darf die Rückleitung nicht hängen"""
    gate = threading.Event()

    class SlowSheet(FakeSheet):
        def call(self, aktion, timeout=120, **d):
            gate.wait(5)
            return super().call(aktion, timeout, **d)

    sheet = SlowSheet()
    s = app.Scanner(str(tmp_path), recognize=FakeRecognizer(), connect=sheet)

    class Fertig:
        def fertig(self, params):
            return 'refresh-tok', 'datei-2'

    s.anmeldung = Fertig()
    t0 = time.time()
    s.google_fertig({})
    assert time.time() - t0 < 1 and s.pc_state()['verbunden'] and s.ab.settings['google']['datei'] == 'datei-2'
    gate.set()
    for _ in range(50):
        if s.pc_state()['tabelle']:
            break
        time.sleep(0.05)
    assert s.pc_state()['tabelle'] == 'Testsammlung'


def test_scanner_google_settings(tmp_path, monkeypatch):
    sheet = FakeSheet()
    s = app.Scanner(str(tmp_path), recognize=FakeRecognizer(), connect=sheet)
    assert not s.pc_state()['verbunden']
    s.set_google('refresh-tok', 'datei-1')
    s.refresh()
    assert s.pc_state()['verbunden'] and s.pc_state()['tabelle'] == 'Testsammlung'
    assert 'refresh-tok' not in json.dumps(s.ab.settings) or os.name != 'nt'
    s2 = app.Scanner(str(tmp_path), recognize=FakeRecognizer(), connect=sheet)            # Neustart: bleibt angemeldet
    assert s2.tab is sheet
    revoked = []
    monkeypatch.setattr(tabelle, 'abmelden', lambda r: revoked.append(r))
    s2.abmelden()
    assert revoked == ['refresh-tok'] and not s2.pc_state()['verbunden'] and 'google' not in s2.ab.settings
    assert app.Scanner(str(tmp_path), recognize=FakeRecognizer(), connect=sheet).tab is None


# ----------------------------------------------------------------------
# Zertifikate und Webserver
# ----------------------------------------------------------------------

def test_certificates_are_kept_and_renewed_for_a_new_address(tmp_path):
    folder = str(tmp_path / 'z')
    p = zert.ensure(folder, ['192.168.1.20'])
    ca = x509.load_pem_x509_certificate(open(p['ca'], 'rb').read())
    nc = ca.extensions.get_extension_for_class(x509.NameConstraints)
    assert nc.critical and x509.DNSName('kartenscanner.invalid') in nc.value.permitted_subtrees
    first = open(p['cert'], 'rb').read()
    zert.ensure(folder, ['192.168.1.20'])
    assert open(p['cert'], 'rb').read() == first             # nichts geändert: dasselbe Zertifikat
    zert.ensure(folder, ['192.168.1.33'])
    cert = x509.load_pem_x509_certificate(open(p['cert'], 'rb').read())
    assert open(p['cert'], 'rb').read() != first and cert.issuer == ca.subject
    sans = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert [str(ip) for ip in sans.get_values_for_type(x509.IPAddress)] == ['192.168.1.33']
    assert zert.ca_der(folder)[:1] == b'\x30'
    assert all(ip != '127.0.0.1' for ip in zert.local_ips()) or zert.local_ips() == ['127.0.0.1']


@pytest.fixture
def served(setup, tmp_path):
    s, sheet, rec = setup
    srv = web.serve(s, str(tmp_path), pc_port=0, phone_port=0, ips=['127.0.0.1'])
    yield s, sheet, rec, srv
    for x in srv['server']:
        x.shutdown()
        x.server_close()


def phone(srv, tmp_path, method, path, body=None, key=None, headers=None):
    ctx = ssl.create_default_context(cafile=os.path.join(str(tmp_path), 'scanner', 'zertifikat', 'ca.crt'))
    port = srv['server'][1].server_address[1]
    conn = http.client.HTTPSConnection('127.0.0.1', port, context=ctx, timeout=10)  # prüft Kette und Adresse
    h = dict(headers or {})
    if key:
        h['X-Key'] = key
    conn.request(method, path, body=body, headers=h)
    r = conn.getresponse()
    data = r.read()
    conn.close()
    return r.status, data


def pc(srv, method, path, body=None, host=None, header=True):
    port = srv['port']
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
    h = {'Host': host or '127.0.0.1:%d' % port}
    if header:
        h['X-Kartenscanner'] = '1'
    conn.request(method, path, body=json.dumps(body or {}) if method == 'POST' else None, headers=h)
    r = conn.getresponse()
    data = r.read()
    conn.close()
    return r.status, data


def test_phone_page_needs_the_key_and_a_valid_certificate(served, tmp_path):
    s, sheet, rec, srv = served
    key = s.ab.settings['schluessel']
    assert srv['handy'].endswith('/?k=' + key)
    status, html = phone(srv, tmp_path, 'GET', '/')
    assert status == 200 and b'<html' in html
    assert phone(srv, tmp_path, 'POST', '/api/start', b'{}')[0] == 403
    assert phone(srv, tmp_path, 'POST', '/api/start', b'{}', key='falsch')[0] == 403
    try:  # ohne Schlüssel liest der Scanner kein Foto (sonst wartete er hier auf 30 MB): 403, oder die Verbindung ist zu
        status = phone(srv, tmp_path, 'POST', '/api/foto?lauf=x', b'abc', headers={'Content-Length': str(30 << 20)})[0]
    except (ConnectionError, ssl.SSLError):
        status = 403
    assert status == 403
    status, data = phone(srv, tmp_path, 'POST', '/api/start', b'{}', key=key)
    assert status == 200 and json.loads(data)['verbunden'] is True
    status, data = phone(srv, tmp_path, 'POST', '/api/lauf', json.dumps({'art': 'neu', 'name': 'W'}).encode(), key=key)
    lauf = json.loads(data)['id']
    status, data = phone(srv, tmp_path, 'POST', '/api/vorschau', JPEG, key=key)
    assert json.loads(data) == {'ok': True, 'umrisse': [], 'schaerfe': None, 'unscharf': False}
    rec.pages.append([1])
    status, data = phone(srv, tmp_path, 'POST', '/api/foto?lauf=' + lauf, JPEG, key=key)
    page = json.loads(data)['seite']
    status, data = phone(srv, tmp_path, 'POST', '/api/status', json.dumps({'lauf': lauf}).encode(), key=key)
    assert json.loads(data)['seitenListe'][0]['id'] == page
    assert json.loads(phone(srv, tmp_path, 'POST', '/api/anfragen', b'{}', key=key)[1]) == {'ok': True, 'anfragen': []}
    assert phone(srv, tmp_path, 'GET', '/bild/' + page)[0] == 403
    status, img = phone(srv, tmp_path, 'GET', '/bild/%s?k=%s&b=60' % (page, key))
    assert status == 200 and cv2.imdecode(np.frombuffer(img, np.uint8), cv2.IMREAD_COLOR).shape[0] == 60  # lange Seite
    status, der = phone(srv, tmp_path, 'GET', '/ca.crt')
    assert status == 200 and x509.load_der_x509_certificate(der).subject.rfc4514_string().startswith('O=Kartenscanner')
    status, data = phone(srv, tmp_path, 'POST', '/api/lauf', json.dumps({'art': 'neu', 'name': 'w'}).encode(), key=key)
    assert status == 200 and json.loads(data)['ok'] is False and 'gibt es schon' in json.loads(data)['fehler']
    status, data = phone(srv, tmp_path, 'POST', '/api/status', b'{"x": 1}', key=key)
    assert status == 400


def test_pc_page_only_for_this_pc(served):
    s, sheet, rec, srv = served
    assert pc(srv, 'GET', '/')[0] == 200
    assert pc(srv, 'GET', '/', host='evil.example:%d' % srv['port'])[0] == 403   # DNS-Rebinding
    assert pc(srv, 'POST', '/api/zustand', header=False)[0] == 403              # fremde Seite (CSRF)
    status, data = pc(srv, 'POST', '/api/zustand')
    state = json.loads(data)
    assert status == 200 and state['handy'] == srv['handy'] and state['tabelle'] == 'Testsammlung'
    status, svg = pc(srv, 'GET', '/qr.svg')
    assert status == 200 and b'<svg xmlns="http://www.w3.org/2000/svg" viewBox=' in svg   # ohne Namensraum kein Bild
    lauf = s.new_lauf('lose')['id']
    (p,) = shoot(s, rec, lauf, [1, 2])
    rec.pages.append([5])
    status, data = pc(srv, 'POST', '/api/umriss', {'seite': p, 'i': None, 'quad': [[0, 0.5], [0.3, 0.5], [0.3, 0.9], [0, 0.9]]})
    assert json.loads(data) == {'ok': True, 'i': 2}
    assert json.loads(pc(srv, 'POST', '/api/karteLoeschen', {'seite': p, 'i': 0})[1]) == {'ok': True}
    assert [k['gewaehlt']['id'] for k in s.page_detail(p)['karten']] == ['sv1-2', 'sv1-5']
    k = close_up(s, rec, lauf, p, 1, 9)
    status, img = pc(srv, 'GET', '/bild/%s?nah=%s' % (p, k['nahFoto']))
    assert status == 200 and img[:2] == b'\xff\xd8'                   # die Nahaufnahme als JPEG
    assert pc(srv, 'GET', '/bild/%s?nah=roh' % p)[0] == 404           # nur Nahaufnahmen, die eine Karte nennt
    rec.pages.append([3])
    status, data = pc(srv, 'POST', '/api/nahUmriss', {'seite': p, 'i': 1, 'quad': [[0, 0], [1, 0], [1, 1], [0, 1]]})
    assert json.loads(data) == {'ok': True, 'i': 1} and s.page_detail(p)['karten'][1]['gewaehlt']['id'] == 'sv1-3'
    status, data = pc(srv, 'GET', '/google?state=fremd&code=x&picked_file_ids=y')
    assert status == 200 and 'abgelaufen' in data.decode('utf-8')                 # ohne gestartete Anmeldung


def test_order_replaces_inserts_and_keeps_photo_order():
    pages = [{'id': 'n2', 'ersetzt': 's2'}, {'id': 'x', 'nach': 's1'}, {'id': 'y', 'nach': 's1'},
             {'id': 'a', 'nach': ''}, {'id': 'z'}, {'id': 'd', 'ersetzt': 's3', 'loeschen': True}, {'id': 'w', 'nach': 's2'}]
    assert plan.order(['s1', 's2', 's3'], pages) == ['a', 's1', 'x', 'y', 'n2', 'w', 'd', 'z']


def shoot_req(s, rec, req, ids):
    """Foto für eine Anfrage aus der Ordneransicht (wie das Handy: ohne seite, mit anfrage)"""
    rec.pages.append(list(ids))
    page = s.photo(req['lauf'], JPEG, '', None, req['id'])['seite']
    run_jobs(s)
    return page


def test_binder_view_retake_insert_and_shifted_cards(setup):
    """#72: Karte 10 in die Mitte von Seite 1 gesteckt, alles rutscht ein Fach weiter, Karte 9 landet auf einer neuen
    Seite. Die Warnungen führen durch, am Ende kommt nur Karte 10 neu ins Sheet."""
    s, sheet, rec = setup
    lauf, (p1, p2, p3) = new_binder(s, rec, 'B', [1, 2, 3], [4, 5, 6], [7, 8, 9])
    oid = s.ab.laeufe[lauf]['ordner']
    assert [e['art'] for e in s.binder_view(oid)['seiten']] == ['gespeichert'] * 3

    r = s.binder_action(oid, 'foto', p2)                      # erst Seite 2: Karte 3 steht noch auf Seite 1
    assert r['ersetzt'] == p2 and s.binder_view(oid)['seiten'][1]['wartet']
    up = r['lauf']
    n2 = shoot_req(s, rec, r, [3, 4, 5])
    d = s.page_detail(n2)
    assert d['ersetzt'] == p2 and [(f['id'], f['stand']) for f in d['fehlend']] == [('sv1-6', 'offen')]
    v = d['karten'][0]['verschoben']
    assert (v['seite'], v['nr'], v['nein'], v['gespeichert']) == (p1, 1, False, p1)

    n1 = shoot_req(s, rec, s.binder_action(oid, 'foto', p1), [1, 10, 2])
    assert 'verschoben' not in s.page_detail(n2)['karten'][0]   # Seite 1 ohne Karte 3: erledigt
    assert [(f['id'], f['stand']) for f in s.page_detail(n1)['fehlend']] == [('sv1-3', 'gefunden')]

    n3 = shoot_req(s, rec, s.binder_action(oid, 'foto', p3), [6, 7, 8])
    assert s.page_detail(n2)['fehlend'][0]['stand'] == 'gefunden'
    assert [(f['id'], f['stand']) for f in s.page_detail(n3)['fehlend']] == [('sv1-9', 'offen')]
    r = s.binder_action(oid, 'einfuegen', p3)                  # „Karte auf anderer Seite“ -> „Neue Seite“
    assert [e['art'] for e in s.binder_view(oid)['seiten']] == ['ersetzt', 'ersetzt', 'ersetzt', 'wartet']
    n4 = shoot_req(s, rec, r, [9])
    assert s.page_detail(n3)['fehlend'][0]['stand'] == 'gefunden'

    for p in (n1, n2, n3, n4):
        s.accept(p)
    closing = s.closing(up)
    assert [c['karte']['id'] for c in closing['neu']] == ['sv1-10'] and closing['fehlend'] == []
    close(s, up)
    run_jobs(s)
    assert s.ab.ordner[oid]['seiten'] == [n1, n2, n3, n4]
    assert sheet.count(10, 'B') == 1 and all(sheet.count(i, 'B') == 1 for i in range(1, 10))


def test_binder_delete_page_insert_at_start_and_moved_card_no(setup):
    s, sheet, rec = setup
    lauf, (p1, p2) = new_binder(s, rec, 'B', [1, 2, 3], [4, 5, 6])
    oid = s.ab.laeufe[lauf]['ordner']
    r = s.binder_action(oid, 'loeschen', p2)
    up = r['lauf']
    assert [e['art'] for e in s.binder_view(oid)['seiten']] == ['gespeichert', 'geloescht']
    with pytest.raises(app.Fehler, match='Löschen vorgemerkt'):
        s.binder_action(oid, 'foto', p2)
    assert s.lauf_status(up)['seitenListe'] == []              # das Handy sieht keine Löschung als Foto
    n0 = shoot_req(s, rec, s.binder_action(oid, 'einfuegen', ''), [1, 7])   # zweite Karte 1 und neue Karte 7
    assert s.page_detail(n0)['karten'][0]['verschoben']['seite'] == p1
    s.change_card(n0, 0, {'nichtVerschoben': True})
    assert s.page_detail(n0)['karten'][0]['verschoben']['nein'] is True
    s.accept(n0)
    assert [f['id'] for f in s.closing(up)['fehlend']] == ['sv1-4', 'sv1-5', 'sv1-6']
    close(s, up)
    run_jobs(s)
    assert s.ab.ordner[oid]['seiten'] == [n0, p1]
    assert sheet.count(1, 'B') == 2 and sheet.count(7, 'B') == 1 and sheet.count(4, '') == 1


def test_binder_missing_card_marked_removed(setup):
    s, sheet, rec = setup
    lauf, (p1,) = new_binder(s, rec, 'B', [1, 2, 3])
    oid = s.ab.laeufe[lauf]['ordner']
    n1 = shoot_req(s, rec, s.binder_action(oid, 'foto', p1), [1, 2])
    s.set_missing_ok(n1, 'sv1-3')
    assert s.page_detail(n1)['fehlend'][0]['stand'] == 'entfernt'
    with pytest.raises(app.Fehler, match='neues Foto'):
        s.binder_action(oid, 'loeschen', p1)


def test_moved_card_yes_takes_it_off_the_other_page(setup):
    """#72, Eric 2026-12-12: „Ja, aus Seite 1 entfernen“ ändert die gespeicherte Seite 1 ohne neues Foto"""
    s, sheet, rec = setup
    lauf, (p1, p2) = new_binder(s, rec, 'B', [1, 2, 3], [4, 5, 6])
    oid = s.ab.laeufe[lauf]['ordner']
    r = s.binder_action(oid, 'foto', p2)
    n2 = shoot_req(s, rec, r, [3, 4, 5])
    v = s.page_detail(n2)['karten'][0]['verschoben']
    assert v['seite'] == p1 and v['gespeichert'] == p1 and v['quad']
    c1 = s.take_from_other(n2, 0)['seite']
    copy1 = s.ab.seiten[c1]
    assert copy1['kopie'] == p1 and copy1['ersetzt'] == p1 and os.path.exists(s.ab.foto(c1))
    assert [c.get('weg', False) for c in copy1['karten']] == [False, False, True]
    d = s.page_detail(n2)
    assert 'verschoben' not in d['karten'][0] and d['karten'][0]['info']['aktion'] == 'vorhanden'
    assert s.lauf_status(r['lauf'])['seitenListe'][0]['id'] == n2 and len(s.lauf_status(r['lauf'])['seitenListe']) == 1
    assert [e['art'] for e in s.binder_view(oid)['seiten']] == ['kopie', 'ersetzt']
    with pytest.raises(app.Fehler, match='keiner anderen Seite'):
        s.take_from_other(n2, 0)
    s.accept(n2)
    closing = s.closing(r['lauf'])
    assert closing['neu'] == [] and [f['id'] for f in closing['fehlend']] == ['sv1-6']
    close(s, r['lauf'])
    run_jobs(s)
    assert s.ab.ordner[oid]['seiten'] == [c1, n2]
    assert sheet.count(3, 'B') == 1 and sheet.count(6, '') == 1 and sheet.count(6, 'B') == 0


def test_new_photo_replaces_the_changed_copy(setup):
    s, sheet, rec = setup
    lauf, (p1, p2) = new_binder(s, rec, 'B', [1, 2, 3], [4, 5, 6])
    oid = s.ab.laeufe[lauf]['ordner']
    r = s.binder_action(oid, 'foto', p2)
    n2 = shoot_req(s, rec, r, [3, 4, 5, 6])
    c1 = s.take_from_other(n2, 0)['seite']
    (n1,) = shoot(s, rec, r['lauf'], [1, 2, 9])            # Seite 1 doch am Handy neu fotografiert (ohne Anfrage)
    assert s.ab.seiten[n1]['ersetzt'] == p1 and s.ab.seiten[c1]['status'] == 'verworfen'
    assert [e['art'] for e in s.binder_view(oid)['seiten']] == ['ersetzt', 'ersetzt']
    s.discard(n1)
    c1 = s.take_from_other(n2, 0)['seite']                 # wieder ohne neues Foto, dann per Ordneransicht neu
    req = s.binder_action(oid, 'foto', p1)
    assert s.ab.seiten[c1]['status'] == 'verworfen' and req['ersetzt'] == p1


def test_order_follows_dragged_new_pages_and_lost_anchors():
    pages = [{'id': 'n1', 'nach': 'n2'}, {'id': 'n2', 'nach': 's1'}, {'id': 'n3', 'nach': 'weg'}, {'id': 'n4', 'nach': 'n3'}]
    assert plan.order(['s1', 's2'], pages) == ['s1', 'n2', 'n1', 's2', 'n3', 'n4']


def test_binder_pages_dragged_into_a_new_order(setup):
    """Gespeicherte Seiten bekommen sofort die neue Reihenfolge, eine eingefügte Seite des offenen Scans bleibt, wo sie
    hingezogen wurde, auch nach dem Abschluss"""
    s, sheet, rec = setup
    lauf, (p1, p2, p3) = new_binder(s, rec, 'B', [1, 2, 3], [4, 5, 6], [7, 8, 9])
    oid = s.ab.laeufe[lauf]['ordner']
    assert [c['id'] for c in s.binder_view(oid)['seiten'][0]['liste']] == ['sv1-1', 'sv1-2', 'sv1-3']
    s.binder_reorder(oid, [p3, p1, p2])                                # ohne offenen Scan
    assert s.ab.ordner[oid]['seiten'] == [p3, p1, p2]
    r = s.binder_action(oid, 'einfuegen', p1)
    with pytest.raises(app.Fehler, match='Handy'):                     # solange das Foto aussteht
        s.binder_reorder(oid, [e['id'] for e in s.binder_view(oid)['seiten']])
    n = shoot_req(s, rec, r, [10, 11])
    assert [e['id'] for e in s.binder_view(oid)['seiten']] == [p3, p1, n, p2]
    view = s.binder_reorder(oid, [n, p2, p3, p1])['seiten']
    assert [e['id'] for e in view] == [n, p2, p3, p1] and [e['nr'] for e in view] == [1, 2, 3, 4]
    assert s.ab.ordner[oid]['seiten'] == [p2, p3, p1] and s.ab.seiten[n]['nach'] == ''
    with pytest.raises(app.Fehler, match='nicht mehr aktuell'):
        s.binder_reorder(oid, [n, p2, p3])
    r2 = s.binder_action(oid, 'einfuegen', n)                         # „+“ hinter der neuen Seite
    assert r2['nach'] == n and r2['text'] == 'Neue Seite hinter Seite 1 einfügen'
    n2 = shoot_req(s, rec, r2, [12])
    assert [e['id'] for e in s.binder_view(oid)['seiten']] == [n, n2, p2, p3, p1]
    s.discard(n)                                                       # was dahinter kam, rückt an ihre Stelle
    assert [e['id'] for e in s.binder_view(oid)['seiten']] == [n2, p2, p3, p1]
    s.accept(n2)
    close(s, r['lauf'])
    run_jobs(s)
    assert s.ab.ordner[oid]['seiten'] == [n2, p2, p3, p1] and sheet.count(12, 'B') == 1 and sheet.count(10) == 0


def test_delete_binder_keeps_cards_without_binder(setup):
    """Ordner löschen, „Nicht zugeordnet machen“: die Karten bleiben ohne Ordner, der offene Scan, Seiten und Fotos
    verschwinden vom PC, der Name ist wieder frei"""
    s, sheet, rec = setup
    lauf, (p1, p2) = new_binder(s, rec, 'B', [1, 2, 3], [4, 5])
    oid = s.ab.laeufe[lauf]['ordner']
    r = s.binder_action(oid, 'foto', p1)
    shoot_req(s, rec, r, [1, 2])
    assert s.binder_delete_info(oid) == {'name': 'B', 'seiten': 2, 'karten': 5, 'fotos': 1}
    assert s.binder_delete(oid, 'ohneOrdner')['karten'] == 5
    assert [sheet.count(i, '') for i in range(1, 6)] == [1] * 5 and sheet.count(1, 'B') == 0
    assert oid not in s.ab.ordner and not s.ab.laeufe and not s.ab.seiten
    assert not os.listdir(os.path.join(s.ab.dir, 'seiten')) and s.pc_state()['ordner'] == [] and s.sheet_binders() == []
    s.new_lauf('neu', name='B')


def test_delete_binder_with_its_cards_needs_the_name(setup):
    """„Alle Karten aus dem Sheet löschen“ nur mit dem eingetippten Namen; trifft auch Stücke, die nur im Sheet in
    diesem Ordner stehen"""
    s, sheet, rec = setup
    lauf, _ = new_binder(s, rec, 'Ordner 1', [1, 2])
    oid = s.ab.laeufe[lauf]['ordner']
    sheet.rows += [row('e7', 7, count=2, ordner='Ordner 1'), row('e8', 8)]
    with pytest.raises(app.Fehler, match='Namen'):
        s.binder_delete(oid, 'entfernen', 'Ordner')
    with pytest.raises(app.Fehler, match='wählen'):
        s.binder_delete(oid, 'weg')
    assert oid in s.ab.ordner and sheet.count(1) == 1
    assert s.binder_delete(oid, 'entfernen', '  ordner   1 ')['karten'] == 4
    assert [sheet.count(i) for i in (1, 2, 7, 8)] == [0, 0, 0, 1] and oid not in s.ab.ordner


def test_token_im_mac_schluesselbund(monkeypatch):
    """#95: auf dem Mac liegt das Refresh-Token im Schlüsselbund, über stdin statt in der Befehlszeile"""
    calls, store = [], {}

    def security(args, stdin=None):
        calls.append((args, stdin))
        if args == ['-i']:
            store['t'] = stdin.split('-w "')[1].split('"')[0]
            return ''
        return store['t'] + '\n'
    monkeypatch.setattr(tabelle.os, 'name', 'posix')
    monkeypatch.setattr(tabelle.sys, 'platform', 'darwin')
    monkeypatch.setattr(tabelle, '_security', security)
    v = tabelle.verschluesseln('1//0g-Ab_c.d')
    assert v == 'schluesselbund:' and '1//0g-Ab_c.d' not in ' '.join(calls[0][0])
    assert tabelle.entschluesseln(v) == '1//0g-Ab_c.d'
    with pytest.raises(ValueError):
        tabelle.verschluesseln('a" ; delete-keychain')

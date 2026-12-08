"""Tests der Kartenerkennung mit gezeichneten Testkarten: Karten finden, Nummer lesen (echte OCR-Modelle),
Treffer ordnen, Index, Kartendaten von GitHub, Messen. DINOv2 ersetzt hier ein einfaches Bild-Embedding (verkleinerte
Pixel). Die ONNX-Ausfuhr testet ein Modell mit Zufallsgewichten, nur wenn torch da ist (Workflow kartendaten.yml)."""
import base64
import hashlib
import json
import os
import sys
import time

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from scanner import build_index, daten, measure, vision  # noqa: E402

FONT = '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'


def fake_embed(imgs):
    v = np.stack([cv2.resize(im, (12, 16), interpolation=cv2.INTER_AREA).astype(np.float32).ravel() for im in imgs])
    v -= v.mean(1, keepdims=True)
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def card_image(seed, number, w=490, h=684):
    """Testkarte (BGR): gelber Rand, Zufallsmotiv aus seed, Nummer unten links"""
    rng = np.random.default_rng(seed)
    im = Image.new('RGB', (w, h), (235, 200, 40))
    d = ImageDraw.Draw(im)
    d.rectangle([22, 22, w - 22, h - 22], fill=(245, 240, 225))
    d.rectangle([40, 70, w - 40, int(h * 0.52)], fill=tuple(int(x) for x in rng.integers(0, 255, 3)))
    for _ in range(12):
        x, y = int(rng.integers(40, w - 120)), int(rng.integers(70, int(h * 0.52) - 80))
        d.ellipse([x, y, x + int(rng.integers(30, 110)), y + int(rng.integers(30, 80))],
                  fill=tuple(int(c) for c in rng.integers(0, 255, 3)))
    font = ImageFont.truetype(FONT, 26)
    d.text((40, 28), 'Karte %d' % seed, fill=(20, 20, 20), font=font)
    d.text((40, h - 58), number, fill=(20, 20, 20), font=ImageFont.truetype(FONT, 22))
    return cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)


def binder_page(cards, gap=26, margin=60, tilt=0.04, bg=25):
    """3×3-Ordnerseite, leicht schräg fotografiert -> (JPEG, Ecken jeder Karte im Foto)"""
    ch, cw = cards[0].shape[:2]
    H, W = margin * 2 + 3 * ch + 2 * gap, margin * 2 + 3 * cw + 2 * gap
    page = np.full((H, W, 3), bg, np.uint8)
    corners = []
    for i, c in enumerate(cards):
        r, k = divmod(i, 3)
        y, x = margin + r * (ch + gap), margin + k * (cw + gap)
        page[y:y + ch, x:x + cw] = c
        corners.append([(x, y), (x + cw, y), (x + cw, y + ch), (x, y + ch)])
    src = np.float32([[0, 0], [W, 0], [W, H], [0, H]])
    dst = np.float32([[W * tilt, H * tilt], [W * (1 - tilt / 2), 0], [W, H], [0, H * (1 - tilt)]])
    m = cv2.getPerspectiveTransform(src, dst)
    page = cv2.warpPerspective(page, m, (W, H), borderValue=(bg, bg, bg))
    page = cv2.imdecode(cv2.imencode('.jpg', page, [cv2.IMWRITE_JPEG_QUALITY, 85])[1], cv2.IMREAD_COLOR)
    return page, cv2.perspectiveTransform(np.float32(corners), m)


NUMBERS = ['136/189', '4/102', '25/165', '58/198', '112/086', '7/64', '160/159', '33/202', '91/195']


def make_index(cards, metas):
    resized = [cv2.resize(c, (vision.WARP_W, vision.WARP_H), interpolation=cv2.INTER_AREA) for c in cards]
    return {'vectors': vision.vectors(fake_embed, resized), 'meta': metas}


def meta(i, number, set_id='s%d'):
    num, tot = number.split('/')
    return {'id': (set_id % i) + '-' + num, 'localId': num, 'name': 'Karte %d' % i, 'setId': set_id % i,
            'setName': 'Set', 'official': int(tot), 'image': ''}


@pytest.fixture(scope='module')
def reader():
    return vision.NumberReader()


def test_parse_number():
    p = vision.parse_number
    assert p('PAL DE 136/193 G') == {'num': '136', 'total': 193}
    assert p('TG05/TG30') == {'num': 'TG05', 'total': None}
    assert p('1O5/1I0') == {'num': '105', 'total': 110}
    assert p('X2 019/1650') == {'num': '019', 'total': 165}  # Seltenheitspunkt hinter der Gesamtzahl
    assert p('Promo SWSH123') == {'num': 'SWSH123', 'total': None}
    assert p('') is None and p('Illus. Ken Sugimori') is None
    assert vision.num_key('025') == vision.num_key('25') == ('', 25)
    assert vision.num_key('TG05') == ('TG', 5)
    assert vision.num_match('136', 'DE136') and vision.num_match('025', '25') and vision.num_match('TG05', 'TG5')
    assert not vision.num_match('TG05', '5') and not vision.num_match('136', '137')


def test_find_cards_binder_page_in_reading_order():
    cards = [card_image(i, NUMBERS[i]) for i in range(9)]
    page, corners = binder_page(cards, gap=10)
    quads = vision.find_cards(page)
    assert len(quads) == 9
    assert all(np.abs(q - want).max() < 15 for q, want in zip(quads, corners))  # mit gelbem Rand, nicht nur das Innere
    centers = [q.mean(0) for q in quads]
    for r in range(3):  # Zeile für Zeile, links nach rechts
        row = centers[r * 3:r * 3 + 3]
        assert row[0][0] < row[1][0] < row[2][0]
        if r:
            assert min(c[1] for c in row) > max(c[1] for c in centers[(r - 1) * 3:r * 3])


def test_find_cards_on_a_light_background():
    """Heller Grund: die Karten heben sich nicht hell ab, hier finden die Kanten sie (sonst nur ihr helles Inneres)"""
    page, corners = binder_page([card_image(i, NUMBERS[i]) for i in range(9)], bg=225)
    quads = vision.find_cards(page)
    assert len(quads) == 9
    assert all(np.abs(q - want).max() < 15 for q, want in zip(quads, corners))


TABLE = (80, 140, 190)  # Holztisch (BGR)


def binder_photo(cards, tilt=0.03, shadow=0.6):
    """Wie echte Ordnerfotos: dunkle Seite mit hellen Nähten, Tisch oben und links am Bildrand, Lochrand, leere Hüllen
    (None) mit Spiegelung, ein Notizzettel in der letzten Hülle, links unten Schatten"""
    ch, cw = cards[0].shape[:2]
    pad, seam = 24, 8
    pw, ph = cw + 2 * pad, ch + 2 * pad
    left, top = 170, 130
    W, H = left + 3 * (pw + seam) + 60, top + 3 * (ph + seam) + 40
    img = np.full((H, W, 3), TABLE, np.uint8)
    cv2.rectangle(img, (left - 90, top - 40), (W, H), (38, 36, 35), -1)
    for y in range(top, H - 60, 130):
        cv2.circle(img, (left - 45, y), 15, TABLE, -1)
    pockets = []
    for i, c in enumerate(cards):
        r, k = divmod(i, 3)
        x0, y0 = left + seam + k * (pw + seam), top + seam + r * (ph + seam)
        cv2.rectangle(img, (x0 - seam // 2, y0 - seam // 2), (x0 + pw + seam // 2, y0 + ph + seam // 2), (80, 80, 80), seam)
        pockets.append((x0, y0))
        if c is not None:
            img[y0 + pad:y0 + pad + ch, x0 + pad:x0 + pad + cw] = c
    for i in [i for i, c in enumerate(cards) if c is None]:
        x0, y0 = pockets[i]
        if i == len(cards) - 1:  # Notizzettel, fast quadratisch
            box = cv2.boxPoints(((x0 + pw / 2, y0 + ph / 2), (300, 290), 12)).astype(np.int32)
            cv2.fillConvexPoly(img, box, (200, 240, 250))
        else:  # Spiegelung: heller, unregelmäßiger Fleck
            pts = np.int32([[x0 + 40, y0 + 60], [x0 + pw - 30, y0 + 150], [x0 + pw - 80, y0 + ph - 200],
                            [x0 + 200, y0 + ph - 120], [x0 + 90, y0 + 300]])
            cv2.fillPoly(img, [pts], (245, 235, 225))
    yy, xx = np.mgrid[0:H, 0:W]
    img = (img * (1 - shadow * np.clip(1.6 * yy / H - xx / W - 0.3, 0, 1))[..., None]).astype(np.uint8)
    src = np.float32([[0, 0], [W, 0], [W, H], [0, H]])
    dst = np.float32([[W * tilt, 0], [W, H * tilt], [W * (1 - tilt), H], [0, H * (1 - tilt)]])
    img = cv2.warpPerspective(img, cv2.getPerspectiveTransform(src, dst), (W, H), borderValue=TABLE)
    img = cv2.imdecode(cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, 80])[1], cv2.IMREAD_COLOR)
    corners = [[(x0 + pad, y0 + pad), (x0 + pad + cw, y0 + pad), (x0 + pad + cw, y0 + pad + ch), (x0 + pad, y0 + pad + ch)]
               for x0, y0 in pockets]
    return img, cv2.perspectiveTransform(np.float32(corners), cv2.getPerspectiveTransform(src, dst))


def test_find_cards_on_a_real_looking_binder_page():
    """Auf echten Ordnerfotos fanden die Kanten leere Hüllen und die ganze Seite statt der Karten"""
    cards = [card_image(i, NUMBERS[i]) if i in (0, 1, 3, 4, 6) else None for i in range(9)]
    photo, corners = binder_photo(cards)
    quads = vision.find_cards(photo)
    assert len(quads) == 5
    for q, want in zip(quads, corners[[0, 1, 3, 4, 6]]):  # die Karte, nicht Hülle, Motiv oder Seite
        assert np.abs(q - want).max() < 15, (q.round(), want.round())


def test_find_cards_tilted_cut_off_and_not_notes():
    """Zweite Fotoreihe: weiße Zettel in leeren Hüllen zählten als Karten, schräg fotografierte und vom Bildrand
    angeschnittene Karten fehlten"""
    note = np.full((684, 490, 3), (235, 240, 245), np.uint8)  # so groß wie eine Karte, mit Kugelschreiber beschriftet
    for y, text in ((280, '0025.1'), (380, 'Mega Raichu')):
        cv2.putText(note, text, (60, y), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (150, 90, 60), 2)
    cards = [card_image(i, NUMBERS[i]) if i % 2 == 0 else note for i in range(9)]
    for c in cards[::2]:  # Kartentext: am Bildrand zählt nur, was bunt und fein gemustert ist
        for y in range(390, 600, 24):
            cv2.putText(c, 'Angriff: 30 Schaden, wirf eine Muenze', (40, y), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (30, 30, 30), 1)
    page, corners = binder_page(cards, tilt=0.15)
    quads = vision.find_cards(page)
    assert len(quads) == 5
    assert all(np.abs(q - want).max() < 15 for q, want in zip(quads, corners[::2]))
    page, corners = binder_page(cards)
    for extra in (10, 49):  # beide Karten links knapp (Motiv ganz zu sehen) und um ein Zehntel angeschnitten
        cut = int(corners[[0, 6]][:, [0, 3], 0].max()) + extra
        quads = vision.find_cards(page[:, cut:])
        assert len(quads) == 5
        for q, want in zip(quads, np.float32(corners[::2] - [cut, 0])):  # die Karte, nicht nur ihr Motiv
            assert cv2.pointPolygonTest(want, tuple(map(float, q.mean(0))), False) > 0
            assert cv2.contourArea(q) > 0.6 * cv2.contourArea(want), (extra, q.round())


def test_scan_page_finds_every_card_and_number_picks_the_reprint(reader):
    cards = [card_image(i, NUMBERS[i]) for i in range(9)]
    metas = [meta(i, NUMBERS[i]) for i in range(9)]
    # Neuauflage von Karte 0 mit gleichem Motiv, andere Nummer; und von Karte 4
    twin0 = card_image(0, '20/30')
    twin4 = card_image(4, '9/99')
    index = make_index(cards + [twin0, twin4], metas + [meta(90, '20/30'), meta(94, '9/99')])
    page = binder_page(cards)[0]
    t0 = time.time()
    res = vision.scan(page, index, fake_embed, reader)
    assert time.time() - t0 < 30
    assert len(res) == 9
    for i, r in enumerate(res):
        assert r['candidates'][0]['id'] == metas[i]['id'], (i, r['number'], r['candidates'][:2])
        assert len(r['candidates']) == 3
        assert base64.b64decode(r['crop'])[:2] == b'\xff\xd8'  # JPEG
    assert res[0]['candidates'][0]['numberMatch']
    assert res[0]['candidates'][1]['id'] == 's90-20'  # die Neuauflage als Alternative


def test_scan_page_reprint_on_the_page_wins_by_number(reader):
    cards = [card_image(i, NUMBERS[i]) for i in range(9)]
    cards[0] = card_image(0, '20/30')  # auf der Seite liegt die Neuauflage
    metas = [meta(i, NUMBERS[i]) for i in range(9)]
    index = make_index([card_image(i, NUMBERS[i]) for i in range(9)] + [cards[0]], metas + [meta(90, '20/30')])
    res = vision.scan(binder_page(cards)[0], index, fake_embed, reader)
    assert res[0]['candidates'][0]['id'] == 's90-20'


def test_scan_given_rectangles_instead_of_searching(reader):
    """Am PC von Hand gezogenes Rechteck: scan erkennt genau diese Karte, die Ecken dürfen in jeder Reihenfolge kommen"""
    cards = [card_image(i, NUMBERS[i]) for i in range(9)]
    metas = [meta(i, NUMBERS[i]) for i in range(9)]
    page, corners = binder_page(cards)
    h, w = page.shape[:2]
    res = vision.scan(page, make_index(cards, metas), fake_embed, reader, whole=False, quads=[corners[4][[2, 0, 3, 1]]])
    assert len(res) == 1 and res[0]['candidates'][0]['id'] == metas[4]['id']
    assert np.abs(np.float32(res[0]['quad']) * [w, h] - corners[4]).max() < 1


def test_card_vector_gives_the_same_similarity_as_the_hits(reader):
    """PC-Suche (#77): Mit dem gespeicherten Bildvektor bekommt jede Karte im Index dieselbe Ähnlichkeit wie bei den
    Treffern, auch eine außerhalb der Treffer. Unbekannte ids und ein Vektor eines anderen Modells bleiben leer."""
    cards = [card_image(i, NUMBERS[i]) for i in range(9)]
    metas = [meta(i, NUMBERS[i]) for i in range(9)]
    page, corners = binder_page(cards)
    index = make_index(cards, metas)
    res = vision.scan(page, index, fake_embed, reader, top=2, whole=False, quads=[corners[4]], vector=True)
    ids = [m['id'] for m in metas]
    got = vision.similarity(index, res[0]['vektor'], ids + ['gibt-es-nicht'])
    assert sorted(got) == sorted(ids)
    for c in res[0]['candidates']:
        assert abs(got[c['id']] - c['score']) < 2e-3        # float16 im Vektor
    assert max(got, key=got.get) == metas[4]['id']
    assert vision.similarity(index, base64.b64encode(np.zeros(7, np.float16).tobytes()).decode(), ids) == {}
    assert 'vektor' not in vision.scan(page, index, fake_embed, reader, whole=False, quads=[corners[4]])[0]


def test_single_card_filling_the_photo(reader):
    card = card_image(3, '58/198')
    index = make_index([card_image(i, NUMBERS[i]) for i in range(9)], [meta(i, NUMBERS[i]) for i in range(9)])
    res = vision.scan(card, index, fake_embed, reader)
    assert len(res) == 1 and res[0]['candidates'][0]['id'] == 's3-58'


def test_photo_without_cards_gives_one_guess(reader):
    noise = np.random.default_rng(1).integers(0, 255, (600, 800, 3), dtype=np.uint8)
    index = make_index([card_image(0, '1/2')], [meta(0, '1/2')])
    res = vision.scan(noise, index, fake_embed, reader)
    assert len(res) == 1 and len(res[0]['candidates']) == 1


def test_onnx_export_matches_torch_and_scans(reader, tmp_path):
    """Aufbau wie facebook/dinov2-base mit Zufallsgewichten: ONNX gleich torch, Vektoren normiert, ganzer Ablauf"""
    torch = pytest.importorskip('torch')
    transformers = pytest.importorskip('transformers')
    pytest.importorskip('onnxscript')
    from scanner import export_model
    cfg = transformers.Dinov2Config(hidden_size=768, num_hidden_layers=12, num_attention_heads=12, intermediate_size=3072,
                                    patch_size=14, image_size=518)
    torch.manual_seed(0)
    model = transformers.Dinov2Model(cfg).eval()
    path = str(tmp_path / 'dino.onnx')
    export_model.export(model, path)
    assert export_model.check(model, path) < 1e-4
    dino = vision.Dino(path)
    cards = [card_image(i, NUMBERS[i]) for i in range(9)]
    v = vision.vectors(dino, [cv2.resize(c, (vision.WARP_W, vision.WARP_H)) for c in cards])
    assert v.shape == (9, 1536) and v.dtype == np.float32 and np.allclose(np.linalg.norm(v, axis=1), 1, atol=1e-5)
    res = vision.scan(binder_page(cards)[0], {'vectors': v, 'meta': [meta(i, NUMBERS[i]) for i in range(9)]}, dino, reader)
    assert len(res) == 9


# ---------------------------------------------------------------------------
# Index
# ---------------------------------------------------------------------------

def test_build_index_skips_pocket_and_missing_images_and_only_adds_new(tmp_path, monkeypatch):
    sets = [{'id': 'swsh3', 'name': 'Darkness Ablaze'}, {'id': 'A1', 'name': 'Genetic Apex'}]
    full = {'swsh3': {'name': 'Darkness Ablaze', 'cardCount': {'official': 189},
                      'cards': [{'id': 'swsh3-136', 'localId': '136', 'name': 'Furret', 'image': 'u/136'},
                                {'id': 'swsh3-137', 'localId': '137', 'name': 'X', 'image': None}]},
            'A1': {'name': 'Genetic Apex', 'cards': [{'id': 'A1-1', 'localId': '1', 'name': 'Bulbasaur', 'image': 'p/1'}]}}

    def get(url):
        return sets if url.endswith('/sets') else full[url.rsplit('/', 1)[1]]
    fetched = []

    def fetch(url):
        fetched.append(url)
        return card_image(136, '136/189', 245, 342)
    path = str(tmp_path / 'index.npz')
    assert build_index.update(fake_embed, get, fetch, path) == (1, 0)
    assert fetched == ['u/136/low.jpg']
    idx = build_index.load(path)
    assert [m['id'] for m in idx['meta']] == ['swsh3-136'] and idx['meta'][0]['official'] == 189
    assert idx['vectors'].shape[0] == 1
    assert build_index.update(fake_embed, get, fetch, path) == (0, 0) and len(fetched) == 1


def test_build_index_stops_at_the_deadline_and_the_next_run_goes_on(tmp_path, monkeypatch):
    cards = [{'id': 's-%d' % i, 'localId': str(i), 'name': 'K', 'image': 'u/%d' % i} for i in range(5)]

    def get(url):
        return [{'id': 's', 'name': 'S'}] if url.endswith('/sets') else {'name': 'S', 'cards': cards}
    path = str(tmp_path / 'index.npz')
    fetch = lambda url: card_image(int(url.split('/')[1]), '1/5', 245, 342)  # noqa: E731
    assert build_index.update(fake_embed, get, fetch, path, batch=2, deadline=time.time() - 1) == (0, 5)
    assert build_index.load(path) is None
    now = [0]

    def slow(url):  # die erste Runde braucht die ganze Zeit
        now[0] = 10 ** 12
        return fetch(url)
    monkeypatch.setattr(build_index.time, 'time', lambda: now[0])
    assert build_index.update(fake_embed, get, slow, path, batch=2, deadline=1) == (2, 3)
    monkeypatch.undo()
    assert len(build_index.load(path)['meta']) == 2
    assert build_index.update(fake_embed, get, fetch, path, batch=2) == (3, 0)
    assert [m['id'] for m in build_index.load(path)['meta']] == ['s-%d' % i for i in range(5)]


def test_get_image_waits_out_outages_but_not_missing_images(monkeypatch):
    png = cv2.imencode('.png', np.zeros((4, 3, 3), np.uint8))[1].tobytes()
    answers, slept = [], []

    class Answer:
        def __init__(self, status):
            self.status_code, self.content = status, png

    def get(url, timeout):
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return Answer(a)
    monkeypatch.setattr(build_index.requests, 'get', get)
    monkeypatch.setattr(build_index.time, 'sleep', slept.append)
    answers[:] = [build_index.requests.ConnectionError(), 503, 429, 200]
    assert build_index.get_image('u').shape == (4, 3, 3) and slept == [15, 30, 60]
    answers[:], slept[:] = [404], []
    assert build_index.get_image('u') is None and slept == []
    answers[:] = [500] * 5
    assert build_index.get_image('u') is None and len(slept) == 4 and not answers
    answers[:], slept[:] = [503, 200], []                      # Liste der Sets: ein 503 bricht den Lauf nicht mehr ab
    Answer.json = lambda self: {'id': 'hgss3'}
    assert build_index.get_json('u') == {'id': 'hgss3'} and slept == [15]
    answers[:] = [404]
    with pytest.raises(RuntimeError, match='HTTP 404'):
        build_index.get_json('u')


# ---------------------------------------------------------------------------
# Kartendaten von GitHub
# ---------------------------------------------------------------------------

class FakeGitHub:
    """Release „kartendaten“ mit Beschreibung und Dateien; zählt die Abrufe"""

    def __init__(self, files, cards=9):
        self.files = dict(files)
        self.calls = []
        self.offline = False
        self.cards = cards

    def manifest(self):
        return {'files': {n: {'sha256': hashlib.sha256(b).hexdigest(), 'bytes': len(b)} for n, b in self.files.items()},
                'cards': self.cards, 'complete': True, 'updated': '2026-12-07 03:20 UTC'}

    def __call__(self, url, stream=False, timeout=None):
        import requests
        if self.offline:
            raise requests.ConnectionError('kein Netz')
        name = url.rsplit('/', 1)[1]
        self.calls.append(name)
        gh = self

        class R:
            def raise_for_status(self):
                pass

            def json(self):
                return gh.manifest()

            def iter_content(self, n):
                b = gh.files[name]
                return [b[i:i + n] for i in range(0, len(b), n)]
        return R()


def test_kartendaten_are_loaded_once_updated_and_checked(tmp_path):
    gh = FakeGitHub({daten.MODEL: b'modell-1' * 1000, daten.INDEX: b'index-1'})
    lines = []
    info = daten.ensure(str(tmp_path), gh, lines.append)
    assert info['cards'] == 9 and (tmp_path / daten.MODEL).read_bytes() == b'modell-1' * 1000
    assert gh.calls == [daten.MANIFEST, daten.MODEL, daten.INDEX] and any('Lade Kartendaten' in x for x in lines)
    gh.calls.clear()
    daten.ensure(str(tmp_path), gh, lines.append)
    assert gh.calls == [daten.MANIFEST]  # nichts geändert: nur die Beschreibung
    gh.files[daten.INDEX] = b'index-2'
    gh.calls.clear()
    daten.ensure(str(tmp_path), gh, lines.append)
    assert gh.calls == [daten.MANIFEST, daten.INDEX] and (tmp_path / daten.INDEX).read_bytes() == b'index-2'
    # beschädigt angekommen: alte Dateien bleiben, weiter mit dem alten Stand
    gh.files[daten.INDEX] = b'index-3'
    good = gh.manifest
    gh.manifest = lambda: dict(good(), files=dict(good()['files'], **{daten.INDEX: {'sha256': '0' * 64, 'bytes': 7}}))
    kept = daten.ensure(str(tmp_path), gh, lines.append)
    assert kept['files'][daten.INDEX]['sha256'] == hashlib.sha256(b'index-2').hexdigest()
    assert (tmp_path / daten.INDEX).read_bytes() == b'index-2' and not (tmp_path / (daten.INDEX + '.part')).exists()
    assert any('nicht aktualisiert' in x for x in lines)
    # ohne Netz: was da ist
    gh.offline = True
    assert daten.ensure(str(tmp_path), gh, lines.append)['cards'] == 9


def test_kartendaten_missing_without_network(tmp_path):
    gh = FakeGitHub({})
    gh.offline = True
    with pytest.raises(daten.Missing):
        daten.ensure(str(tmp_path / 'neu'), gh, print)


def test_manifest_describes_the_files(tmp_path):
    (tmp_path / daten.MODEL).write_bytes(b'm')
    (tmp_path / daten.INDEX).write_bytes(b'ix')
    info = daten.write_manifest(str(tmp_path), 9, False)
    assert info['files'][daten.INDEX] == {'sha256': hashlib.sha256(b'ix').hexdigest(), 'bytes': 2}
    assert daten.read_manifest(str(tmp_path)) == info and info['complete'] is False


# ---------------------------------------------------------------------------
# Messen ohne Server
# ---------------------------------------------------------------------------

def test_measure_scans_every_photo_in_a_folder_like_the_app(tmp_path, reader, monkeypatch, capsys):
    cards = [card_image(i, NUMBERS[i]) for i in range(9)]
    metas = [meta(i, NUMBERS[i]) for i in range(9)]
    cv2.imwrite(str(tmp_path / 'b.jpg'), binder_page(cards)[0])
    cv2.imwrite(str(tmp_path / 'a.jpg'), cards[3])
    (tmp_path / 'liste.txt').write_text('kein Foto')
    lines = []
    res = measure.measure(str(tmp_path), make_index(cards, metas), fake_embed, reader, lines.append)
    assert [p['photo'] for p in res] == ['a.jpg', 'b.jpg']
    assert res[0]['cards'][0]['candidates'][0]['id'] == 's3-58'
    assert [c['candidates'][0]['id'] for c in res[1]['cards']] == [m['id'] for m in metas]
    assert len(res[1]['cards'][0]['candidates']) > 3  # mehr als die drei der App
    assert any('liste.txt' in line and 'übersprungen' in line for line in lines)
    assert any('b.jpg: 9 Karten' in line for line in lines)
    steps = res[1]['steps']
    assert set(steps) == {'bildvergleich', 'nummer', 'rest'} and abs(sum(steps.values()) - res[1]['seconds']) < 0.3
    # wie die App: lange Seite höchstens 3000 Pixel, kleine Fotos bleiben
    assert measure.app_photo(np.zeros((4000, 2000, 3), np.uint8)).shape[:2] == (3000, 1500)
    assert measure.app_photo(cards[0]).shape == cards[0].shape
    # ohne Kartendaten und ohne Ordner: Hinweis statt Absturz
    monkeypatch.setattr(daten, 'ensure', lambda folder: (_ for _ in ()).throw(daten.Missing('Keine Kartendaten: kein Netz')))
    assert measure.main([str(tmp_path)]) == 1 and 'Keine Kartendaten' in capsys.readouterr().out
    assert measure.main([str(tmp_path / 'gibt-es-nicht')]) == 2


def test_measure_main_with_data_writes_the_result_next_to_the_photos(tmp_path, reader, monkeypatch, capsys):
    cards = [card_image(i, NUMBERS[i]) for i in range(9)]
    metas = [meta(i, NUMBERS[i]) for i in range(9)]
    photos = tmp_path / 'Fotos mit Ümlaut'
    photos.mkdir()
    cv2.imencode('.jpg', binder_page(cards)[0])[1].tofile(str(photos / 'seite.jpg'))
    build_index.save(make_index(cards, metas), str(tmp_path / 'index.npz'))
    monkeypatch.setattr(build_index, 'DATA', str(tmp_path))
    monkeypatch.setattr(build_index, 'INDEX', str(tmp_path / 'index.npz'))
    monkeypatch.setattr(daten, 'ensure', lambda folder: {'cards': 9, 'complete': False, 'updated': 'heute'})
    monkeypatch.setattr(vision, 'Dino', lambda path: fake_embed)
    assert measure.main([str(photos)]) == 0
    out = capsys.readouterr().out
    assert 'noch nicht fertig gebaut' in out and '1 Fotos, 9 Karten' in out
    res = json.loads((photos / 'ergebnis.json').read_text(encoding='utf-8'))
    assert res['index'] == 9 and res['data'] == 'heute'
    assert [c['candidates'][0]['id'] for c in res['photos'][0]['cards']] == [m['id'] for m in metas]

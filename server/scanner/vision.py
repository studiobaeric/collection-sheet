"""Karten im Foto finden, mit dem Index vergleichen und die Nummer prüfen (Kartenerkennung, #19).

Ablauf pro Foto: Karten ausschneiden und gerade ziehen (OpenCV), ganze Karte und Motiv mit DINOv2 in Vektoren
umrechnen, mit allen Kartenbildern im Index vergleichen (Kosinus), dann die gelesene Nummer (PaddleOCR-Modelle über
RapidOCR) als Prüfung: Neuauflagen mit gleichem Motiv unterscheiden sich nur in Nummer und Set.
"""
import base64
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

CARD_RATIO = 88 / 63            # Höhe / Breite einer Pokémon-Karte
WARP_W, WARP_H = 500, 698       # gerade gezogene Karte (genug Auflösung für die Nummer)
FULL_SIZE = (224, 308)          # (Breite, Höhe) fürs Modell, Vielfache der Patchgröße 14
ART_SIZE = (308, 224)
ART_BOX = (0.08, 0.10, 0.92, 0.54)   # Motiv: links, oben, rechts, unten (Anteil der Karte)
NUMBER_BOX = (0.0, 0.88, 1.0, 1.0)   # unterer Rand mit der Nummer
TOP_K = 30                      # so viele ähnlichste Karten prüft die Nummer
NUM_BONUS = 0.08                # passende Nummer: Neuauflage mit gleichem Motiv richtig einordnen
TOTAL_BONUS = 0.03              # passende Gesamtzahl des Sets („/189“)
MAX_CARDS = 12


# ---------------------------------------------------------------------------
# Karten finden
# ---------------------------------------------------------------------------

def _order(pts):
    """4 Punkte -> oben links, oben rechts, unten rechts, unten links"""
    pts = np.asarray(pts, dtype=np.float32).reshape(4, 2)
    s, d = pts.sum(1), np.diff(pts, axis=1).ravel()
    return np.array([pts[s.argmin()], pts[d.argmin()], pts[s.argmax()], pts[d.argmax()]], dtype=np.float32)


def _inside(pt, quad):
    return cv2.pointPolygonTest(quad.reshape(-1, 1, 2), (float(pt[0]), float(pt[1])), False) >= 0


def _shapes(mask):
    """Kartenförmige Umrisse in einer Schwarz-Weiß-Maske -> [{'area', 'center', 'quad', 'edge', 'strict'}]
    strict: gerade von oben fotografiert (Seitenverhältnis nahe 1,4, nicht am Bildrand)"""
    h, w = mask.shape
    found = []
    for c in cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]:
        hull = cv2.convexHull(c)
        area = cv2.contourArea(hull)
        if area < 0.02 * h * w:  # eine Karte auf einer Ordnerseite mit 9 Karten hat etwa 5 bis 8 %
            continue
        (cx, cy), (rw, rh), _ = cv2.minAreaRect(hull)
        if min(rw, rh) == 0:
            continue
        ratio = max(rw, rh) / min(rw, rh)
        fill = area / (rw * rh)
        # gerade von oben 1,4; schräg fotografiert oder auf gewölbter Seite zwischen 1,1 und 1,9
        if not 1.1 <= ratio <= 1.9 or fill < 0.8:
            continue
        approx = cv2.approxPolyDP(hull, 0.03 * cv2.arcLength(hull, True), True)
        quad = approx if len(approx) == 4 else cv2.boxPoints(cv2.minAreaRect(hull))
        x, y, bw, bh = cv2.boundingRect(hull)
        edge = x < 2 or y < 2 or x + bw > w - 2 or y + bh > h - 2
        found.append({'area': area, 'center': (cx, cy), 'quad': _order(quad), 'edge': edge,
                      'strict': 1.2 <= ratio <= 1.6 and fill >= 0.85 and not edge})
    return found


def _card_like(img, quad, at_edge):
    """Bunt und mit Schrift? Notizzettel (weiß mit etwas Tinte) und Spiegelungen (eine Farbe, glatt) nicht. Am Bildrand
    sieht auch eine abgeschnittene Spiegelung kartenförmig aus, dort zählt nur eine deutlich bunte Karte mit Schrift.
    Grenzen gemessen an Erics Ordnerfotos: Zettel Farbstreuung bis 4, Karten ab 6."""
    card = cv2.resize(warp(img, quad), (250, 349), interpolation=cv2.INTER_AREA)[17:-17, 12:-12]
    lab = cv2.cvtColor(card, cv2.COLOR_BGR2LAB).astype(np.float32)
    colors = np.hypot(lab[..., 1].std(), lab[..., 2].std())
    detail = np.abs(cv2.Laplacian(cv2.cvtColor(card, cv2.COLOR_BGR2GRAY), cv2.CV_32F)).mean()
    return colors >= 9 and detail >= 9 if at_edge else colors >= 5


def _on_dark(gray, quad):
    """Liegt die Karte auf dunklem Grund? Der Streifen außen ist höchstens halb so hell wie der Kartenrand innen."""
    c = quad.mean(0)

    def band(a, b):
        m = np.zeros(gray.shape, np.uint8)
        cv2.fillConvexPoly(m, np.int32(c + (quad - c) * a), 1)
        cv2.fillConvexPoly(m, np.int32(c + (quad - c) * b), 0)
        return np.median(gray[m > 0])
    return band(1.08, 1.0) < 0.5 * band(1.0, 0.94)


def find_cards(img):
    """Ecken aller Karten im Foto (in Lesereihenfolge) -> [np.array 4x2 float32]; leer, wenn keine gefunden"""
    h, w = img.shape[:2]
    scale = 1000.0 / max(h, w)
    small = cv2.resize(img, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA)
    blur = cv2.GaussianBlur(small, (5, 5), 0)
    # Ordnerseite: Karten sind hell auf dunklem Grund. Leere Hüllen, Spiegelungen, Zettel und der Tisch am Rand fallen so
    # weg (Kanten fanden auf echten Ordnerfotos Hüllen und ganze Seiten). Fester Schwellwert (Otsu) behält den hellen Kartenrand,
    # der örtliche trennt Karten vom Tisch, von Spiegelungen und findet Karten im Schatten.
    gray = cv2.cvtColor(blur, cv2.COLOR_BGR2GRAY)
    otsu = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
    local = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 101, -10)
    k5 = np.ones((5, 5), np.uint8)
    found = _shapes(cv2.morphologyEx(otsu, cv2.MORPH_OPEN, k5)) + _shapes(cv2.morphologyEx(local, cv2.MORPH_OPEN, k5))
    found = [f for f in found if _card_like(img, f['quad'] / scale, f['edge'])]
    if not any(_on_dark(gray, f['quad']) for f in found):
        # heller Grund (weißer Tisch, helle Seite): Kanten je Farbkanal, ein gelber Rand auf Hellgrau zeigt sich im Blaukanal
        edges = np.max([cv2.Canny(blur[:, :, k], 30, 100) for k in range(3)], axis=0)
        found = [f for f in _shapes(cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=2))
                 if _card_like(img, f['quad'] / scale, f['edge'])]
    # Behälter weg (z. B. die ganze Ordnerseite oder zwei Karten, die im Bild zusammenhängen): enthält 2 oder mehr andere,
    # die nicht ineinander liegen. Rand, Motivrahmen und Hülle einer Karte liegen ineinander und zählen als einer.
    def inner(f):
        return [g for g in found if g is not f and g['area'] < f['area'] and _inside(g['center'], f['quad'])]

    def tops(f):
        kids = inner(f)
        return sum(1 for g in kids if not any(d['area'] > g['area'] and _inside(g['center'], d['quad']) for d in kids))
    found = [f for f in found if tops(f) < 2]
    # Schräge, gewölbte und angeschnittene Karten nur dort, wo keine gerade liegt: sonst gewinnt eine Karte samt Spiegelung
    # daneben oder ein Stück Tisch mit Karte gegen die Karte selbst. Viel kleinere gerade Formen darin (Motivrahmen) zählen nicht.
    strict = [f for f in found if f['strict']]
    big = 1.6 * max([f['area'] for f in strict], default=np.inf)
    found = strict + [f for f in found if not f['strict'] and f['area'] <= big and not any(
        g['area'] > 0.5 * f['area'] and (_inside(f['center'], g['quad']) or _inside(g['center'], f['quad'])) for g in strict)]
    # Verschachtelte (Motivrahmen in der Karte, doppelte Kanten): die größte bleibt
    keep = []
    for f in sorted(found, key=lambda f: -f['area']):
        if not any(_inside(f['center'], k['quad']) for k in keep):
            keep.append(f)
    keep = keep[:MAX_CARDS]
    if not keep:
        return []
    # Lesereihenfolge: Zeilen von oben nach unten, darin von links nach rechts
    row_h = 0.5 * np.median([np.sqrt(k['area'] * CARD_RATIO) for k in keep])
    keep.sort(key=lambda k: k['center'][1])
    rows, last_y = [], None
    for k in keep:
        if last_y is None or k['center'][1] - last_y > row_h:
            rows.append([])
        rows[-1].append(k)
        last_y = k['center'][1]
    out = []
    for r in rows:
        out += [k['quad'] / scale for k in sorted(r, key=lambda k: k['center'][0])]
    return out


def warp(img, quad):
    """Karte gerade ziehen, immer hochkant"""
    q = _order(quad)
    if np.linalg.norm(q[1] - q[0]) > np.linalg.norm(q[3] - q[0]):  # liegt quer: um 90° drehen
        q = np.roll(q, -1, axis=0)
    dst = np.array([[0, 0], [WARP_W - 1, 0], [WARP_W - 1, WARP_H - 1], [0, WARP_H - 1]], dtype=np.float32)
    return cv2.warpPerspective(img, cv2.getPerspectiveTransform(q, dst), (WARP_W, WARP_H))


def crop_box(card, box):
    h, w = card.shape[:2]
    return card[round(box[1] * h):round(box[3] * h), round(box[0] * w):round(box[2] * w)]


# ---------------------------------------------------------------------------
# Nummer lesen
# ---------------------------------------------------------------------------

_DIGITS = str.maketrans({'O': '0', 'o': '0', 'D': '0', 'I': '1', 'l': '1', '|': '1'})
_SLASH = re.compile(r'([A-Z]{0,4})([0-9OoDIl|]{1,4})\s*/\s*([A-Z]{0,4})([0-9OoDIl|]{1,3})')  # Gesamtzahl höchstens dreistellig: „001/159 ●“ liest die OCR als „001/1590“
_PROMO = re.compile(r'\b(SWSH|SVP|SM|XY|BW|DP|HGSS|SV|TG|GG)\s?(\d{1,4})\b')


def parse_number(text):
    """OCR-Text vom Kartenrand -> {'num': '136', 'total': 189 oder None} oder None"""
    t = str(text or '')
    m = _SLASH.search(t)
    if m:
        num = m.group(1) + m.group(2).translate(_DIGITS)
        tot = m.group(4).translate(_DIGITS)
        return {'num': num, 'total': int(tot) if tot.isdigit() and not m.group(3) else None}
    m = _PROMO.search(t.upper())
    return {'num': m.group(1) + m.group(2), 'total': None} if m else None


def num_key(s):
    """'TG05' -> ('TG', 5), '025' -> ('', 25), sonst der Text in Großbuchstaben"""
    m = re.match(r'^([A-Z]*)\s*0*(\d+)$', str(s).strip().upper())
    return (m.group(1), int(m.group(2))) if m else str(s).strip().upper()


def num_match(local_id, num):
    """Passt die gelesene Nummer zur Karte? Ohne Buchstaben auf der Karte zählen nur die Ziffern („DE136“ = „136“)."""
    a, b = num_key(local_id), num_key(num)
    if isinstance(a, tuple) and isinstance(b, tuple) and not a[0]:
        return a[1] == b[1]
    return a == b


class NumberReader:
    """Liest die Nummer unten auf der Karte (PP-OCR-Modelle von PaddleOCR über RapidOCR, ohne Download)."""

    def __init__(self):
        from rapidocr_onnxruntime import RapidOCR
        # Text suchen in Streifengröße und ohne Drehprüfung (die Karte ist schon gerade). Von sich aus bläst RapidOCR den
        # flachen Streifen auf 736 Pixel Höhe auf: auf Erics HD-Fotos 4-mal so langsam und 5 von 55 Nummern weniger richtig.
        # Ein Thread je Karte, scan liest alle Karten gleichzeitig: Viele Threads je Karte bremsten die kleinen Modelle auf
        # Erics PC mit 24 Kernen (1,2 s pro Karte).
        self.ocr = RapidOCR(det_limit_type='max', use_cls=False, intra_op_num_threads=1)

    def __call__(self, card):
        strip = crop_box(card, NUMBER_BOX)
        strip = cv2.resize(strip, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        res, _ = self.ocr(strip)
        text = ' '.join(r[1] for r in res or [])
        return text, parse_number(text)


# ---------------------------------------------------------------------------
# Vergleichen
# ---------------------------------------------------------------------------

class Dino:
    """DINOv2 (Meta, Apache 2.0) als ONNX-Datei (scanner.export_model): Bilder (RGB, gleiche Größe) -> normierte Vektoren.
    Läuft mit ONNX Runtime auf dem Prozessor, ohne torch: Das hält die Windows-exe klein."""
    MEAN = np.array([0.485, 0.456, 0.406], np.float32)
    STD = np.array([0.229, 0.224, 0.225], np.float32)

    def __init__(self, path):
        import onnxruntime as ort
        self.session = ort.InferenceSession(path, providers=['CPUExecutionProvider'])

    def __call__(self, imgs):
        x = ((np.stack(imgs).astype(np.float32) / 255 - self.MEAN) / self.STD).transpose(0, 3, 1, 2)
        v = self.session.run(None, {'pixel_values': np.ascontiguousarray(x)})[0]
        return v / np.linalg.norm(v, axis=1, keepdims=True)


def card_views(card):
    """gerade gezogene Karte (BGR) -> (ganze Karte, Motiv) in Modellgröße, RGB"""
    rgb = cv2.cvtColor(card, cv2.COLOR_BGR2RGB)
    full = cv2.resize(rgb, FULL_SIZE, interpolation=cv2.INTER_AREA)
    art = cv2.resize(crop_box(rgb, ART_BOX), ART_SIZE, interpolation=cv2.INTER_AREA)
    return full, art


def vectors(embed, cards):
    """Ein Vektor pro Karte aus ganzer Karte und Motiv (beide normiert, zusammen Länge 1)"""
    views = [card_views(c) for c in cards]
    full = embed([v[0] for v in views])
    art = embed([v[1] for v in views])
    return (np.hstack([full, art]) / np.sqrt(2)).astype(np.float32)


def rank(sims, meta, number, top=3):
    """Ähnlichkeiten einer Karte zu allen im Index -> die besten `top` nach Bild und Nummer"""
    k = min(TOP_K, len(sims))
    idx = np.argpartition(-sims, k - 1)[:k]
    out = []
    for i in idx:
        m = meta[i]
        hit = bool(number) and num_match(m['localId'], number['num'])
        bonus = NUM_BONUS if hit else 0.0
        if hit and number.get('total') and m.get('official') == number['total']:
            bonus += TOTAL_BONUS
        out.append(dict(m, score=round(float(sims[i]), 4), numberMatch=hit, _rank=float(sims[i]) + bonus))
    out.sort(key=lambda c: -c['_rank'])
    for c in out:
        del c['_rank']
    return out[:top]


def thumb(card, width=160):
    small = cv2.resize(card, (width, round(width * CARD_RATIO)), interpolation=cv2.INTER_AREA)
    return base64.b64encode(cv2.imencode('.jpg', small, [cv2.IMWRITE_JPEG_QUALITY, 70])[1]).decode('ascii')


def scan(img, index, embed, read_number, top=3, times=None):
    """Foto (BGR) -> [{crop, number, candidates}] in Lesereihenfolge. index: {'vectors': (N, D), 'meta': [..]}
    times: dict, bekommt die Sekunden je Schritt (bildvergleich, nummer, rest)"""
    t0 = time.perf_counter()
    quads = find_cards(img)
    if quads:
        cards = [warp(img, q) for q in quads]
    else:  # nichts gefunden: das ganze Foto als eine Karte (Foto einer einzelnen Karte bis zum Rand)
        cards = [cv2.resize(img, (WARP_W, WARP_H), interpolation=cv2.INTER_AREA)]
    t1 = time.perf_counter()
    sims = vectors(embed, cards) @ index['vectors'].T
    t2 = time.perf_counter()
    with ThreadPoolExecutor(min(len(cards), os.cpu_count() or 1)) as pool:
        numbers = list(pool.map(read_number, cards))
    t3 = time.perf_counter()
    out = [{'crop': thumb(card), 'number': text.strip(), 'candidates': rank(s, index['meta'], number, top)}
           for card, s, (text, number) in zip(cards, sims, numbers)]
    if times is not None:
        times.update(bildvergleich=t2 - t1, nummer=t3 - t2, rest=t1 - t0 + time.perf_counter() - t3)
    return out

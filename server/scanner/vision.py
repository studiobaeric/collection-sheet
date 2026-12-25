"""Karten im Foto finden, mit dem Index vergleichen und die Nummer prüfen (Kartenerkennung, #19).

Ablauf pro Foto: Karten ausschneiden und gerade ziehen (OpenCV), ganze Karte und Motiv mit DINOv2 in Vektoren
umrechnen, mit allen Kartenbildern im Index vergleichen (Kosinus), dann die gelesene Nummer (PaddleOCR-Modelle über
RapidOCR) als Prüfung: Neuauflagen mit gleichem Motiv unterscheiden sich nur in Nummer und Set.
"""
import base64
import difflib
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


def _tall(quad):
    """Hochkant? (linke und rechte Seite länger als obere und untere)"""
    n = [np.linalg.norm(quad[i] - quad[(i + 1) % 4]) for i in range(4)]
    return n[1] + n[3] > n[0] + n[2]


def _skew(quad):
    """Größte Abweichung eines Eckwinkels von 90 Grad"""
    out = 0
    for i in range(4):
        a, b = quad[i - 1] - quad[i], quad[(i + 1) % 4] - quad[i]
        cos = a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9)
        out = max(out, abs(90 - np.degrees(np.arccos(np.clip(cos, -1, 1)))))
    return out


def _ransac(c, short):
    """Ecken aus den vier längsten geraden Stücken des Umrisses statt aus seiner Hülle: ein anhängender Streifen (Rand des
    Toploaders, Spiegelung) oder eine fehlende Ecke zieht so keine Seite schräg. None, wenn keine vier Seiten da sind.
    c: Umriss mit allen Punkten (CHAIN_APPROX_NONE), short: kurze Seite der Form"""
    pts = c.reshape(-1, 2).astype(np.float32)
    rng = np.random.default_rng(0)  # fester Startwert: gleiches Foto, gleiche Ecken
    lines = []
    for _ in range(6):
        if len(pts) < 20:
            break
        i, j = rng.integers(0, len(pts), (2, 200))
        d = pts[j] - pts[i]
        n = np.linalg.norm(d, axis=1)
        ok = n > 0.3 * short
        if not ok.any():
            break
        a, d, n = pts[i[ok]], d[ok], n[ok]
        few = pts[::4]  # zum Zählen reicht jeder vierte Punkt
        count = (np.abs(d[:, :1] * (few[None, :, 1] - a[:, 1:]) - d[:, 1:] * (few[None, :, 0] - a[:, :1])) < 2.0 * n[:, None]).sum(1)
        b = count.argmax()
        inl = np.abs(d[b, 0] * (pts[:, 1] - a[b, 1]) - d[b, 1] * (pts[:, 0] - a[b, 0])) < 2.0 * n[b]
        vx, vy, x0, y0 = cv2.fitLine(pts[inl], cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
        lines.append((np.array([x0, y0]), np.array([vx, vy]), int(inl.sum())))
        pts = pts[~inl]
    center = c.reshape(-1, 2).mean(0)
    sides = {}
    for p, u, k in lines:
        horiz = abs(u[0]) > abs(u[1])
        key = (horiz, bool(p[1] < center[1]) if horiz else bool(p[0] < center[0]))
        if k >= 0.4 * short and (key not in sides or sides[key][2] < k):
            sides[key] = (p, u, k)
    if len(sides) < 4:
        return None
    order = [sides[(True, True)], sides[(False, False)], sides[(True, False)], sides[(False, True)]]  # oben, rechts, unten, links
    quad = []
    for i in range(4):
        (p, u, _), (q, v, _) = order[i - 1], order[i]
        m = np.array([u, -v]).T
        if abs(np.linalg.det(m)) < 0.3:  # Nachbarseiten fast parallel
            return None
        quad.append(p + np.linalg.solve(m, q - p)[0] * u)
    return _order(quad)


def _shapes(mask):
    """Kartenförmige Umrisse in einer Schwarz-Weiß-Maske -> [{'area', 'center', 'quad', 'edge', 'strict', 'skew', 'tall'}]
    strict: gerade von oben fotografiert (Seitenverhältnis nahe 1,4, nicht am Bildrand)"""
    h, w = mask.shape
    found = []
    for c in cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)[0]:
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
        quad = _order(approx if len(approx) == 4 else cv2.boxPoints(cv2.minAreaRect(hull)))
        # Ecken der Hülle schief (Toploader-Rand oder Spiegelung hängt an der Karte, eine Ecke fehlt): aus den Kanten neu
        r = _ransac(c, min(rw, rh)) if _skew(quad) > 3 else None
        if r is not None and 0.75 < cv2.contourArea(r) / area < 1.1:
            quad = r
        x, y, bw, bh = cv2.boundingRect(hull)
        edge = x < 2 or y < 2 or x + bw > w - 2 or y + bh > h - 2
        found.append({'area': area, 'center': (cx, cy), 'quad': quad, 'edge': edge, 'skew': _skew(quad), 'tall': _tall(quad),
                      'strict': 1.2 <= ratio <= 1.6 and fill >= 0.85 and not edge})
    return found


def _card_like(img, quad, at_edge):
    """Bunt und mit Schrift? Notizzettel (weiß mit etwas Tinte) und Spiegelungen (eine Farbe, glatt) nicht. Am Bildrand
    sieht auch eine abgeschnittene Spiegelung kartenförmig aus, dort zählt nur eine deutlich bunte Karte mit Schrift.
    Grenzen gemessen an Erics Ordnerfotos: Zettel Farbstreuung bis 4, Karten ab 6."""
    card = warp(img, quad)
    small = cv2.resize(card, (250, 349), interpolation=cv2.INTER_AREA)[17:-17, 12:-12]
    lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB).astype(np.float32)
    colors = np.hypot(lab[..., 1].std(), lab[..., 2].std())
    return colors >= 9 and sharpness(card) >= 9 if at_edge else colors >= 5


def sharpness(card):
    """Schärfe (und Schrift) einer gerade gezogenen Karte: mittlerer Betrag des Laplace-Filters auf 250×349 Pixeln ohne Rand"""
    small = cv2.resize(card, (250, 349), interpolation=cv2.INTER_AREA)[17:-17, 12:-12]
    return float(np.abs(cv2.Laplacian(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), cv2.CV_32F)).mean())


def _on_dark(gray, quad):
    """Liegt die Karte auf dunklem Grund? Der Streifen außen ist höchstens halb so hell wie der Kartenrand innen."""
    c = quad.mean(0)

    def band(a, b):
        m = np.zeros(gray.shape, np.uint8)
        cv2.fillConvexPoly(m, np.int32(c + (quad - c) * a), 1)
        cv2.fillConvexPoly(m, np.int32(c + (quad - c) * b), 0)
        return np.median(gray[m > 0])
    return band(1.08, 1.0) < 0.5 * band(1.0, 0.94)


def _pick(found):
    """Aus allen kartenförmigen Umrissen die Karten wählen"""
    # Behälter weg (z. B. die ganze Ordnerseite oder zwei Karten, die im Bild zusammenhängen): enthält 2 oder mehr andere,
    # die nicht ineinander liegen. Rand, Motivrahmen und Hülle einer Karte liegen ineinander und zählen als einer.
    # Nur Formen in der Lage der meisten (hochkant) zählen: Motiv- und Attackenkasten liegen quer und machen sonst aus
    # einer Karte einen Behälter (Nahaufnahme: Celebi wurde in zwei Kästen zerlegt).
    tall = sum(f['tall'] for f in found) * 2 >= len(found)

    def inner(f):
        return [g for g in found if g is not f and g['area'] < f['area'] and _inside(g['center'], f['quad'])
                and g['tall'] == tall]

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
        hit = [i for i, k in enumerate(keep) if _inside(f['center'], k['quad'])]
        if not hit:
            keep.append(f)
        elif len(hit) == 1 and keep[hit[0]]['skew'] > 8 >= f['skew'] and f['area'] >= 0.6 * keep[hit[0]]['area']:
            keep[hit[0]] = f  # schiefe Form (Karte samt Hüllenrand) gegen eine gerade, kaum kleinere darin tauschen
    return keep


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
    keep = _pick(found)
    if not any(_on_dark(gray, f['quad']) for f in found):
        # heller Grund (weißer Tisch, helle Seite): Kanten je Farbkanal, ein gelber Rand auf Hellgrau zeigt sich im Blaukanal
        edges = np.max([cv2.Canny(blur[:, :, k], 30, 100) for k in range(3)], axis=0)
        light = _pick([f for f in _shapes(cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=2))
                       if _card_like(img, f['quad'] / scale, f['edge'])])
        # Karten in Toploadern auf dunkler Seite: der helle Toploader-Rand sieht wie heller Grund aus, dort fanden die Kanten
        # die ganze Seite als eine Karte oder nur Motiv- und Attackenkästen. Darum gewinnt der Weg mit mehr Karten, bei
        # gleich vielen der mit den größeren (auf hellem Grund fand der Schwellwert nur das helle Innere der Karten).
        if (len(light), sum(f['area'] for f in light)) > (len(keep), sum(f['area'] for f in keep)):
            keep = light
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

    def lang(self, card):
        """Sprache der Karte aus dem Text der Attacken -> 'DE', 'EN', … oder '' (nicht erkannt)"""
        res, _ = self.ocr(crop_box(card, LANG_BOX))
        return guess_lang(' '.join(r[1] for r in res or []))


# ---------------------------------------------------------------------------
# Sprache der Karte
# ---------------------------------------------------------------------------

LANG_BOX = (0.0, 0.50, 1.0, 0.90)  # Attacken, Schwäche, Rückzug: Text in der Sprache der Karte (etwa 0,5 s je Karte)
# Häufige Wörter auf Karten, ohne Akzente und Umlaute (die OCR liest „Schwäche“ meist als „Schwache“)
_LANG_WORDS = {
    'DE': 'wirf munze munzen schwache resistenz ruckzug gegner gegners deines deiner deinen deine attacke kopf zahl '
          'ablagestapel fahigkeit schadenspunkte schadenspunkt schadensmarken bank aktive aktiven ziehe lege jetzt',
    'EN': 'weakness resistance retreat flip coin coins heads tails damage your opponent opponents attack discard '
          'ability this each does card cards if',
    'FR': 'faiblesse retraite degats lancez piece pieces votre adversaire face pile defaussez attaque talent carte cette',
    'IT': 'debolezza resistenza ritirata danni lancia moneta testa croce avversario tuo tuoi carta attacco abilita',
    'ES': 'debilidad resistencia retirada dano danos lanza moneda cara cruz rival tus carta ataque habilidad este',
    'PT': 'fraqueza recuo dano jogue moeda coroa oponente seu sua carta ataque habilidade este',
    'NL': 'zwakte weerstand terugtrekken schade gooi munt kop tegenstander jouw kaart aanval',
    'PL': 'slabosc odpornosc wycofanie obrazen rzuc moneta orzel reszka przeciwnika twoj karta atak',
}
_WORD_LANGS = {}
for _k, _v in _LANG_WORDS.items():
    for _w in _v.split():
        _WORD_LANGS.setdefault(_w, set()).add(_k)
_LONG_WORDS = [w for w in _WORD_LANGS if len(w) >= 5]
_FOLD = str.maketrans('äöüßàáâãçèéêëìíîïñòóôõùúûýłńśźżąęć', 'aousaaaaceeeeiiiinoooouuuylnszzaec')
_SIMPLIFIED = set('这伤弃对宝击电场将给')  # nur in vereinfachtem Chinesisch (chinesische Drucke wie CSV8C)


def guess_lang(text):
    """OCR-Text -> Sprachcode wie im Sheet (LANGS) oder ''. Verlesene Wörter („Ruckxug“) zählen, wenn sie einem
    bekannten fast gleichen. Die OCR liest chinesische Schrift, japanische Kana kaum: Japanisch erkennt sie an Kana
    oder „抵抗力“ ohne vereinfachte Zeichen. Einzelne Schriftzeichen liest sie auch aus Energiesymbolen, deshalb
    zählen erst mehrere."""
    t = str(text or '')
    score = dict.fromkeys(_LANG_WORDS, 0)
    for w in re.findall(r'[a-z]+', t.lower().translate(_FOLD)):
        langs = _WORD_LANGS.get(w)
        if langs is None and len(w) >= 5:
            near = difflib.get_close_matches(w, _LONG_WORDS, n=1, cutoff=0.8)
            langs = _WORD_LANGS[near[0]] if near else None
        for k in langs or ():
            score[k] += 1
    best = max(score, key=score.get)
    if score[best] >= 2 and sorted(score.values())[-2] < score[best]:
        return best
    kana = len(re.findall(r'[\u3040-\u30ff]', t))
    han = len(re.findall(r'[\u4e00-\u9fff]', t))
    if len(re.findall(r'[\uac00-\ud7af]', t)) >= 4:
        return 'KO'
    if kana + han >= 4:
        return 'JP' if kana >= 2 or ('抵抗力' in t and not _SIMPLIFIED & set(t)) else 'ZH'
    return ''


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


def similarity(index, vektor, ids):
    """Bildvektor einer Karte (aus scan mit vector=True) -> {id: Ähnlichkeit} für die ids, die im Index stehen; derselbe
    Wert wie 'score' der Treffer. Passt der Vektor nicht zum Index (anderes Modell), leer."""
    v = np.frombuffer(base64.b64decode(vektor), np.float16).astype(np.float32)
    if v.size != index['vectors'].shape[1]:
        return {}
    if 'rows' not in index:
        index['rows'] = {m['id']: i for i, m in enumerate(index['meta'])}
    return {i: round(float(index['vectors'][index['rows'][i]] @ v), 4) for i in ids if i in index['rows']}


def thumb(card, width=160):
    small = cv2.resize(card, (width, round(width * CARD_RATIO)), interpolation=cv2.INTER_AREA)
    return base64.b64encode(cv2.imencode('.jpg', small, [cv2.IMWRITE_JPEG_QUALITY, 70])[1]).decode('ascii')


def scan(img, index, embed, read_number, top=3, times=None, whole=True, read_lang=None, quads=None, vector=False):
    """Foto (BGR) -> [{crop, quad, number, candidates[, lang]}] in Lesereihenfolge. index: {'vectors': (N, D), 'meta': [..]}
    quad: Ecken der Karte im Foto, als Anteil von Breite und Höhe. whole: ohne gefundene Karte das ganze Foto als eine
    Karte nehmen (Foto einer einzelnen Karte bis zum Rand); sonst bleibt die Liste leer (leere Ordnerseite).
    read_lang: liest zusätzlich die Sprache (NumberReader.lang). times: dict, bekommt die Sekunden je Schritt
    (bildvergleich, nummer, rest). quads: Ecken der Karten in Pixeln (am PC von Hand gezogen) statt selbst suchen.
    vector: je Karte auch ihr Bildvektor ('vektor', float16 als Base64) für similarity()"""
    t0 = time.perf_counter()
    h, w = img.shape[:2]
    quads = find_cards(img) if quads is None else [_order(q) for q in quads]
    if quads:
        cards = [warp(img, q) for q in quads]
    elif whole:
        quads = [np.float32([[0, 0], [w, 0], [w, h], [0, h]])]
        cards = [cv2.resize(img, (WARP_W, WARP_H), interpolation=cv2.INTER_AREA)]
    else:
        cards = []
    out = []
    t1 = t2 = t3 = time.perf_counter()
    if cards:
        vecs = vectors(embed, cards)
        sims = vecs @ index['vectors'].T
        t2 = time.perf_counter()

        def read(card):
            return read_number(card), read_lang(card) if read_lang else None
        with ThreadPoolExecutor(min(len(cards), os.cpu_count() or 1)) as pool:
            reads = list(pool.map(read, cards))
        t3 = time.perf_counter()
        for card, q, v, s, ((text, number), lang) in zip(cards, quads, vecs, sims, reads):
            c = {'crop': thumb(card), 'quad': [[round(float(x) / w, 4), round(float(y) / h, 4)] for x, y in q],
                 'number': text.strip(), 'candidates': rank(s, index['meta'], number, top)}
            if read_lang:
                c['lang'] = lang
            if vector:
                c['vektor'] = base64.b64encode(v.astype(np.float16).tobytes()).decode('ascii')
            out.append(c)
    if times is not None:
        times.update(bildvergleich=t2 - t1, nummer=t3 - t2, rest=t1 - t0 + time.perf_counter() - t3)
    return out

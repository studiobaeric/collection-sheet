"""Was beim Übernehmen ins Sheet passiert: Seiten gegen die Sammlung abgleichen (#70).

Im Sheet steht je Exemplar nur der Ordnername (Zusatzspalte „Ordner“), der PC kennt die Seiten eines Ordners mit ihren
Karten. Bei einem neuen Ordner und bei losen Karten kommt jede Karte dazu, mit Haken „zuordnen“ bevorzugt als
vorhandenes Exemplar ohne Ordner. Eine Aktualisierung gleicht erst beim Abschluss den ganzen Ordner ab: Karten auf den
Seiten (soll) gegen Exemplare mit diesem Ordner im Sheet (ist). So zählt eine Karte, die nur auf eine andere Seite
gewandert ist, weder als neu noch als fehlend.

Ein Vorgang (op) betrifft immer ein Stück:
  {'op': 'neu', 'id', 'variant', 'cond', 'lang', 'ordner'}   neues Exemplar
  {'op': 'zuordnen', 'eid', 'ordner'}                        ein Stück einer Zeile ohne Ordner bekommt den Ordner
  {'op': 'ohneOrdner', 'eid'}                                ein Stück verliert seinen Ordner
  {'op': 'entfernen', 'eid'}                                 ein Stück weniger
"""
from collections import Counter


def chosen(card):
    """Karte auf einer Seite -> gewählte Karte ({id, name, localId, setId, setName, image, …}) oder None"""
    if card.get('weg'):
        return None
    if card.get('eigene'):
        return card['eigene']
    k = card.get('kandidaten') or []
    i = card.get('wahl', 0)
    return k[i] if 0 <= i < len(k) else None


def ids_of(page):
    return [c['id'] for c in map(chosen, page.get('karten') or []) if c]


def overlap(a, b):
    """gleiche Karten in zwei Listen (mit Wiederholungen)"""
    return sum((Counter(a) & Counter(b)).values())


def match(ids, stored, taken=()):
    """Welche gespeicherte Seite zeigt das Foto? stored: [(seiten_id, [ids])] -> seiten_id oder None (neue Seite).
    Die mit den meisten gleichen Karten, mindestens 2 (bei Seiten mit 1 oder 2 Karten reicht 1)."""
    best, most = None, 0
    for sid, old in stored:
        n = overlap(ids, old)
        if sid not in taken and n >= (1 if len(old) <= 2 else 2) and n > most:
            best, most = sid, n
    return best


def units(bestand, ordner):
    """Exemplare mit diesem Ordner, je Stück eine Eintrag-ID -> {Karten-ID: [eid, …]}"""
    out = {}
    for r in bestand:
        if r.get('id') and (r.get('ordner') or '') == ordner:
            out.setdefault(r['id'], []).extend([r['eid']] * max(0, int(r.get('count') or 0)))
    return out


class Pool:
    """Exemplare ohne Ordner, die ein Scan zuordnen darf. Vergebene Stücke zählen nicht mehr."""

    def __init__(self, bestand, reserved=()):
        self.rows, self.left = {}, {}
        for r in bestand:
            if r.get('id') and not (r.get('ordner') or '') and int(r.get('count') or 0) > 0:
                self.rows.setdefault(r['id'], []).append(r)
                self.left[r['eid']] = int(r['count'])
        for eid in reserved:
            if self.left.get(eid):
                self.left[eid] -= 1

    def choices(self, card_id):
        return [r for r in self.rows.get(card_id, []) if self.left[r['eid']] > 0]

    def take(self, eid):
        self.left[eid] -= 1


def _same(r):
    return r.get('variant'), r.get('cond'), r.get('lang'), r.get('version', '')


def add_op(card, pick, ordner, pool, zuordnen):
    """Vorgang für eine Karte, die ein Stück braucht -> (op, info für die Prüfseite).
    info: {'aktion': 'zuordnen', 'exemplar': Zeile, 'auswahl': [Zeilen, wenn mehrere verschiedene passen]} oder
    {'aktion': 'neu'}. Mit card['exemplar'] (Eintrag-ID) hat der Nutzer unter mehreren gewählt."""
    if zuordnen and ordner and not card.get('neuesExemplar'):
        rows = pool.choices(pick['id'])
        if rows:
            row = next((r for r in rows if r['eid'] == card.get('exemplar')), rows[0])
            pool.take(row['eid'])
            several = len({_same(r) for r in rows}) > 1
            return ({'op': 'zuordnen', 'eid': row['eid'], 'ordner': ordner},
                    {'aktion': 'zuordnen', 'exemplar': row, 'auswahl': rows if several else []})
    return ({'op': 'neu', 'id': pick['id'], 'variant': card.get('variante') or 'base', 'cond': card.get('zustand') or '',
             'lang': card.get('sprache') or 'DE', 'ordner': ordner}, {'aktion': 'neu'})


def plan_page(page, ordner, bestand, zuordnen, reserved=()):
    """Seite eines neuen Ordners oder lose Karten (ordner '') -> (ops, info je Karte)"""
    pool = Pool(bestand, reserved)
    ops, infos = [], []
    for card in page['karten']:
        pick = chosen(card)
        if not pick:
            infos.append({'aktion': 'weg'})
            continue
        op, info = add_op(card, pick, ordner, pool, zuordnen)
        ops.append(op)
        infos.append(info)
    return ops, infos


def plan_update(ordner, keep, pages, bestand, zuordnen):
    """Abschluss einer Aktualisierung.
    keep: Kartenlisten (ids) der gespeicherten Seiten, die bleiben (beim ganzen Ordner keine)
    pages: die neu fotografierten Seiten in Fotoreihenfolge
    -> (ops für neue Karten, {(seiten_id, i): info}, fehlende Stücke [eid, …])"""
    free = units(bestand, ordner)
    for ids in keep:  # Karten auf Seiten, die bleiben, erklären zuerst je ein Stück
        for x in ids:
            if free.get(x):
                free[x].pop()
    pool = Pool(bestand)
    ops, infos = [], {}
    for page in pages:
        for i, card in enumerate(page['karten']):
            pick = chosen(card)
            if not pick:
                infos[(page['id'], i)] = {'aktion': 'weg'}
            elif free.get(pick['id']):
                free[pick['id']].pop()
                infos[(page['id'], i)] = {'aktion': 'vorhanden'}
            else:
                op, info = add_op(card, pick, ordner, pool, zuordnen)
                ops.append(op)
                infos[(page['id'], i)] = info
    return ops, infos, [eid for eids in free.values() for eid in eids]


def missing_ops(missing, choice, single=None):
    """Fehlende Stücke -> Vorgänge. choice: 'behalten' (ohne Ordner) oder 'entfernen' für alle; single: {Nummer des
    Stücks in missing (als Text): Wahl} für einzelne, die anders sollen"""
    single = single or {}
    return [{'op': 'entfernen' if single.get(str(n), choice) == 'entfernen' else 'ohneOrdner', 'eid': eid}
            for n, eid in enumerate(missing)]


def order(stored, pages):
    """Neue Reihenfolge der Seiten eines Ordners nach einer Aktualisierung (#72).
    stored: gespeicherte Seiten-IDs; pages: neue Fotos und Änderungen in Fotoreihenfolge, je {'id', 'ersetzt',
    'nach', 'loeschen'}. ersetzt: tritt an die Stelle dieser Seite (mit loeschen: sie fällt weg); nach: eingefügt hinter
    diese gespeicherte oder neue Seite ('' am Anfang), ohne nach oder wenn es die Stelle nicht mehr gibt: hinten dran.
    Gelöschte bleiben in der Liste, die Aufrufer lassen sie weg (die Ordneransicht zeigt sie durchgestrichen)."""
    repl = {p['ersetzt']: p['id'] for p in pages if p.get('ersetzt')}
    out = [repl.get(s, s) for s in stored]
    last = {}  # mehrere Seiten hinter derselben Stelle: in Fotoreihenfolge
    todo = [p for p in pages if not p.get('ersetzt')]
    while todo:
        later = []
        for p in todo:
            a = p.get('nach')
            at = last.get(a, repl.get(a, a) if a else None)
            if a is None:
                out.append(p['id'])
                continue
            if a and at not in out:  # hinter einer neuen Seite, die noch nicht steht (Reihenfolge gezogen, #72)
                later.append(p)
                continue
            out.insert(out.index(at) + 1 if at else 0, p['id'])
            last[a] = p['id']
        if len(later) == len(todo):  # die Stelle gibt es nicht mehr
            out.append(later.pop(0)['id'])
        todo = later
    return out

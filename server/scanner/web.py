"""Webserver des Kartenscanners (#70): zwei Seiten aus einem Programm.

  PC-Seite     http://127.0.0.1:8770/             nur am PC selbst: prüfen, übernehmen, Verbindung zum Sheet
  Handy-Seite  https://IP-IM-HEIMNETZ:8771/?k=…   fotografieren. https mit eigenem Zertifikat (zert.py), weil der
                                                  Browser die Live-Kamera nur so erlaubt

Die Handy-Seite antwortet nur mit dem Schlüssel aus dem QR-Code (Kopfzeile X-Key, bei Bildern ?k=). Die PC-Seite nimmt
nur Anfragen an 127.0.0.1 oder localhost an, bei POST nur mit der Kopfzeile X-Kartenscanner: So kann keine fremde
Webseite im Browser des PCs den Scanner bedienen (eine fremde Seite darf diese Kopfzeile nicht ohne Rückfrage setzen).

API: POST /api/NAME mit JSON, Antwort {ok: true, …} oder {ok: false, fehler}. Fotos gehen als JPEG im Rumpf.
"""
import hmac
import html
import io
import json
import os
import ssl
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import cv2
import segno

from . import app, tabelle, zert

PC_PORT = 8770
PHONE_PORT = 8771
MAX_BODY = 40 << 20   # ein Foto vom Handy hat selten mehr als 10 MB
DENIED_BODY = 64 << 10  # so viel liest der Scanner höchstens von einer Anfrage ohne Zugriff
STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static')
TYPES = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
         '.svg': 'image/svg+xml', '.png': 'image/png'}


class Handler(BaseHTTPRequestHandler):
    """Gemeinsam für beide Seiten; die Unterklassen legen fest, wer was darf (allowed) und welche Wege es gibt"""
    protocol_version = 'HTTP/1.1'  # Verbindung bleibt offen: die Vorschaubilder brauchen nicht jedes Mal TLS neu
    server_version = 'Kartenscanner'
    timeout = 60
    scanner = None
    api = {}
    raw = {}       # Wege, die ein Foto im Rumpf bekommen: name -> fn(body, query)
    pages = {}     # GET-Weg -> Datei in static/

    def log_message(self, fmt, *args):  # keine Zeile pro Anfrage in der Konsole
        pass

    def do_GET(self):
        self._run('GET')

    def do_POST(self):
        self._run('POST')

    def _run(self, method):
        url = urlsplit(self.path)
        self.query = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            n = int(self.headers.get('Content-Length') or 0)
            if not self.allowed(method, url.path):
                if n > DENIED_BODY:  # ohne Schlüssel liest der Scanner kein Foto: Verbindung zu, der Rumpf bleibt ungelesen
                    self.close_connection = True
                else:
                    self.rfile.read(n)  # klein: lesen, sonst kommt die Antwort nicht an
                return self._json({'ok': False, 'fehler': 'Kein Zugriff. Bitte den QR-Code am PC neu scannen.'}, 403)
            if n > MAX_BODY:
                self.close_connection = True
                return self._send(413, b'Zu gross', 'text/plain')
            body = self.rfile.read(n) if n else b''
            if method == 'GET':
                return self.get(url.path)
            name = url.path[5:] if url.path.startswith('/api/') else ''
            if name in self.raw:
                res = self.raw[name](body, self.query)
            elif name in self.api:
                res = self.api[name](json.loads(body or b'{}'))
            else:
                return self._json({'ok': False, 'fehler': 'Unbekannt: %s' % url.path}, 404)
            out = {'ok': True}
            out.update(res or {})
            self._json(out)
        except (app.Fehler, tabelle.Fehler) as e:
            self._json({'ok': False, 'fehler': str(e)})
        except (KeyError, ValueError, TypeError, IndexError) as e:
            self.close_connection = True  # z. B. ohne gültige Länge: der Rest der Anfrage ist nicht gelesen
            self._json({'ok': False, 'fehler': 'Ungültige Anfrage (%s).' % type(e).__name__}, 400)
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception as e:  # noqa: BLE001 - die Seite soll eine Meldung bekommen, die Konsole die Einzelheiten
            traceback.print_exc()
            self._json({'ok': False, 'fehler': 'Fehler im Kartenscanner: %s' % e}, 500)

    def get(self, path):
        if path in self.pages:
            with open(os.path.join(STATIC, self.pages[path]), 'rb') as f:
                return self._send(200, f.read(), TYPES[os.path.splitext(self.pages[path])[1]])
        if path.startswith('/bild/'):
            return self._photo(path[6:])
        return self._send(404, b'Nicht gefunden', 'text/plain')

    def _photo(self, page_id):
        """Foto einer Seite (vor der Erkennung das Rohfoto), ?nah=ID die Nahaufnahme einer Karte (ihr nahFoto);
        ?b=PIXEL verkleinert die lange Seite (Vorschaubilder)"""
        ab = self.scanner.ab
        page = ab.seiten.get(page_id)
        if not page:
            return self._send(404, b'Nicht gefunden', 'text/plain')
        nah = self.query.get('nah')
        if nah:  # nur Namen, die eine Karte der Seite nennt: sonst ließe sich jede Datei erfragen
            paths = [ab.foto(page_id, nah)] if any(c.get('nahFoto') == nah for c in page.get('karten') or []) else []
        else:
            paths = [ab.foto(page_id), ab.foto(page_id, 'roh')]
        path = next((p for p in paths if os.path.exists(p)), None)
        if not path:
            return self._send(404, b'Nicht gefunden', 'text/plain')
        with open(path, 'rb') as f:
            data = f.read()
        width = int(self.query.get('b') or 0)
        if 0 < width < 2000:
            data = cv2.imencode('.jpg', app.shrink(app.decode(data), width), [cv2.IMWRITE_JPEG_QUALITY, 75])[1].tobytes()
        self._send(200, data, 'image/jpeg', cache='private, max-age=600')

    def _json(self, data, code=200):
        self._send(code, json.dumps(data, ensure_ascii=False).encode('utf-8'), 'application/json; charset=utf-8')

    def _send(self, code, data, ctype, cache='no-store'):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', cache)
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')  # der Schlüssel in der Adresse geht an niemanden weiter
        self.end_headers()
        self.wfile.write(data)


class TLSServer(ThreadingHTTPServer):
    """https: der Handschlag läuft im Faden der Verbindung, ein langsames Handy hält die anderen nicht auf"""
    daemon_threads = True
    allow_reuse_address = os.name != 'nt'

    def __init__(self, addr, handler, ctx):
        super().__init__(addr, handler)
        self.ctx = ctx

    def finish_request(self, request, client_address):
        request.settimeout(30)
        try:
            tls = self.ctx.wrap_socket(request, server_side=True)
        except (ssl.SSLError, OSError):
            return  # z. B. http statt https, oder das Handy hat das Zertifikat abgelehnt
        try:
            super().finish_request(tls, client_address)
        finally:
            tls.close()


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != 'nt'  # unter Windows dürfte sonst ein zweiter Kartenscanner denselben Port nehmen


def phone_handler(scanner, key, cert_dir):
    s = scanner

    def photo(body, q):
        return s.photo(q['lauf'], body, q.get('seite', ''), int(q['nah']) if q.get('nah') else None, q.get('anfrage', ''))

    class Phone(Handler):
        scanner = s
        pages = {'/': 'handy.html'}
        raw = {'vorschau': lambda body, q: s.preview(body), 'foto': photo}
        api = {
            'start': lambda d: s.start_info(),
            'lauf': lambda d: s.new_lauf(d['art'], d.get('name', ''), d.get('ort', ''), d.get('faecher', 9),
                                         d.get('zuordnen', True), d.get('ordner', ''), d.get('modus', 'seiten')),
            'status': lambda d: s.lauf_status(d['lauf']),
            'anfragen': lambda d: s.phone_requests(),
            'loeschen': lambda d: s.delete_page(d['seite']),
            'ersetzt': lambda d: s.set_replaces(d['seite'], d.get('ersetzt')),
            'fertig': lambda d: s.finish(d['lauf']),
        }

        def allowed(self, method, path):
            if method == 'GET' and path in ('/', '/ca.crt', '/favicon.ico'):
                return True
            given = self.headers.get('X-Key') or self.query.get('k') or ''
            return hmac.compare_digest(given.encode('utf-8'), key.encode('utf-8'))

        def get(self, path):
            if path == '/ca.crt':  # zum Installieren auf dem Handy: danach keine Warnung mehr
                return self._send(200, zert.ca_der(cert_dir), 'application/x-x509-ca-cert')
            return super().get(path)
    return Phone


def pc_handler(scanner, info):
    s = scanner
    hosts = {'127.0.0.1:%d' % info['port'], 'localhost:%d' % info['port']}
    qr = io.BytesIO()  # als eigene Datei mit SVG-Namensraum: ohne ihn zeigt der Browser das Bild nicht (svg_inline lässt ihn weg)
    segno.make(info['handy'], error='m').save(qr, kind='svg', scale=5, border=2, omitsize=True)
    qr = qr.getvalue()

    def neu_laden(d):
        s.refresh()
        return {'fehler': s.sheet_error}

    class Pc(Handler):
        scanner = s
        pages = {'/': 'pc.html'}
        api = {
            'zustand': lambda d: dict(s.pc_state(), handy=info['handy'], handyAlle=info['alle']),
            'seite': lambda d: s.page_detail(d['seite']),
            'karte': lambda d: s.change_card(d['seite'], d['i'], d.get('aenderung') or {}),
            'uebernehmen': lambda d: s.accept(d['seite']),
            'verwerfen': lambda d: s.discard(d['seite']),
            'beideBehalten': lambda d: s.keep_both(d['seite'], d['andere']),
            'handy': lambda d: s.ask_phone(d['seite'], d.get('karte')),
            'umriss': lambda d: s.set_quad(d['seite'], d.get('i'), d['quad']),
            'nahUmriss': lambda d: s.set_quad(d['seite'], d['i'], d['quad'], nah=True),
            'karteLoeschen': lambda d: s.delete_card(d['seite'], d['i']),
            'faecher': lambda d: s.set_slots(d['seite'], d['faecher']),
            'ordner': lambda d: s.binder_view(d['ordner']),
            'ordnerAktion': lambda d: s.binder_action(d['ordner'], d['aktion'], d.get('seite') or ''),
            'fehlendOk': lambda d: s.set_missing_ok(d['seite'], d['karte'], d.get('ok', True)),
            'ausAndererSeite': lambda d: s.take_from_other(d['seite'], d['i']),
            'ordnerReihenfolge': lambda d: s.binder_reorder(d['ordner'], d.get('seiten') or []),
            'ordnerLoeschenInfo': lambda d: s.binder_delete_info(d['ordner']),
            'ordnerLoeschen': lambda d: s.binder_delete(d['ordner'], d.get('wahl', ''), d.get('name', '')),
            'abschluss': lambda d: s.closing(d['lauf']),
            'abschliessen': lambda d: s.close(d['lauf'], d.get('wahl', 'behalten'), d.get('einzeln'), d.get('fehlend')),
            'beenden': lambda d: s.close_simple(d['lauf']),
            'google': lambda d: {'url': s.google_start('http://127.0.0.1:%d/google' % info['port'])},
            'abmelden': lambda d: s.abmelden(),
            'neuLaden': neu_laden,
            'suche': lambda d: {'quelltext': s.sheet_call('suche').get('quelltext')},
            'aehnlich': lambda d: s.similar(d['seite'], d['karte'], d.get('ids') or []),
            'uebersetzen': lambda d: {'name': s.sheet_call('uebersetzen', name=str(d.get('name', ''))).get('name')},
        }

        def allowed(self, method, path):
            # Host: gegen DNS-Rebinding; X-Kartenscanner: eine fremde Seite bekommt diese Kopfzeile nicht durch
            return self.headers.get('Host', '') in hosts and (method == 'GET' or self.headers.get('X-Kartenscanner') == '1')

        def get(self, path):
            if path == '/qr.svg':
                return self._send(200, qr, 'image/svg+xml')
            if path == '/google':  # Rückleitung von Google; state schützt vor fremden Aufrufen (Anmeldung.fertig)
                try:
                    s.google_fertig(self.query)
                    text = ('Angemeldet. Der Kartenscanner verbindet sich jetzt mit der gewählten Tabelle; ob sie '
                            'antwortet, siehst du oben im Kartenscanner.')
                except (app.Fehler, tabelle.Fehler) as e:
                    text = str(e)
                page = ('<!DOCTYPE html><meta charset="utf-8"><title>Kartenscanner</title><body style="font:16px sans-serif;'
                        'padding:24px;max-width:640px"><p>%s</p><p>Du kannst diesen Tab schließen und im Kartenscanner '
                        'weitermachen. <a href="/">Zum Kartenscanner</a></p>') % html.escape(text)
                return self._send(200, page.encode('utf-8'), 'text/html; charset=utf-8')
            return super().get(path)
    return Pc


def serve(scanner, folder, pc_port=PC_PORT, phone_port=PHONE_PORT, ips=None):
    """Beide Server im Hintergrund starten -> {'pc', 'handy', 'alle', 'port', 'server'}. OSError, wenn ein Port belegt
    ist (meist läuft der Kartenscanner schon)."""
    ips = ips or zert.local_ips()
    cert_dir = os.path.join(folder, 'scanner', 'zertifikat')
    cert = zert.ensure(cert_dir, ips)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(cert['cert'], cert['key'])
    key = scanner.ab.settings['schluessel']
    pc = Server(('127.0.0.1', pc_port), Handler)  # erst binden: ist der Port belegt, gleich Bescheid geben
    phone = TLSServer(('0.0.0.0', phone_port), phone_handler(scanner, key, cert_dir), ctx)
    urls = ['https://%s:%d/?k=%s' % (ip, phone.server_address[1], key) for ip in ips]
    info = {'pc': 'http://127.0.0.1:%d/' % pc.server_address[1], 'handy': urls[0], 'alle': urls,
            'port': pc.server_address[1]}
    pc.RequestHandlerClass = pc_handler(scanner, info)
    for srv in (pc, phone):
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    info['server'] = (pc, phone)
    return info

"""Verbindung zum Sheet (#81, seit 1.3.3): Anmeldung mit Google und ein Briefkasten in der Tabelle.

Anmelden: Googles Datei-Auswahl für Desktop-Programme öffnet sich im Browser (Anmeldung.start); man wählt seine
Sammlung, Google leitet an die PC-Seite zurück (127.0.0.1, Anmeldung.fertig). Der Scanner hat danach nur das Recht
drive.file: Zugriff auf diese eine Tabelle, auf nichts sonst. Das Refresh-Token liegt unter Windows mit DPAPI
verschlüsselt in den Einstellungen, auf dem Mac im Schlüsselbund (verschluesseln, #95).

Anfragen (Tabelle.call): Der Scanner hängt sie über die Sheets-API als Zeilen an das versteckte Blatt
Kartenscanner-Eingang (ID, 'anfrage', Teil, Teile, Zeit, '~' + Stück des JSON {aktion, …}). Das Sheet beantwortet
sie selbst (onChange, sonst spätestens nach 5 Minuten; kartenscannerEingang in Code.gs) mit Zeilen 'antwort' und
derselben ID, die Antwort ist JSON {ok: true, …} oder {ok: false, fehler}. Wegräumen tut nur das Sheet.

OAuth-Client-ID und -Secret schreibt der exe-Bau aus den GitHub-Secrets in google_client.json (nicht im Repo); zum
Entwickeln gehen auch die Umgebungsvariablen KARTENSCANNER_GOOGLE_ID und KARTENSCANNER_GOOGLE_SECRET.
"""
import base64
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.parse

import requests

AUTH = 'https://accounts.google.com/o/oauth2/v2/auth'
TOKEN = 'https://oauth2.googleapis.com/token'
REVOKE = 'https://oauth2.googleapis.com/revoke'
SCOPE = 'https://www.googleapis.com/auth/drive.file'
SHEET_MIME = 'application/vnd.google-apps.spreadsheet'
API = 'https://sheets.googleapis.com/v4/spreadsheets/'
EINGANG = 'Kartenscanner-Eingang'
STUECK = 40000      # eine Zelle fasst 50.000 Zeichen
WARTEN_AB = 20      # Sekunden: danach zeigt die PC-Seite „Wartet aufs Sheet …“
ZEITLIMIT = 420     # das 5-Minuten-Netz im Sheet plus die Antwort selbst
NACHSEHEN = 2.0     # Sekunden: höchstens so lange liegt eine fertige Antwort ungelesen (#86; 60 Lesezugriffe/Minute erlaubt)
VERALTET = 'Die Sammlung hat sich inzwischen geändert'  # Anfang von SCANNER_STALE in src/Code.gs
CLIENT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'google_client.json')
ALT = 'Diese Tabelle hat kein Blatt „%s“: Sie hat eine Version vor 1.3.3, oder „Karten erfassen“ lief dort noch nie. ' \
      'Bitte in der Tabelle Pokémon > Karten erfassen öffnen, dann hier „Neu laden“.' % EINGANG


class Fehler(Exception):
    """Das Sheet ist nicht erreichbar oder hat abgelehnt (Text für die PC-Seite)"""


class _Bremse(Exception):
    """Google meldet zu viele Anfragen (HTTP 429): etwas langsamer weiter"""


def client():
    """(Client-ID, Secret) des Google-Cloud-Projekts"""
    cid, sec = os.environ.get('KARTENSCANNER_GOOGLE_ID'), os.environ.get('KARTENSCANNER_GOOGLE_SECRET')
    if not cid and os.path.exists(CLIENT_FILE):
        with open(CLIENT_FILE, encoding='utf-8') as f:
            data = json.load(f)
        cid, sec = data.get('id'), data.get('secret')
    if not cid or not sec:
        raise Fehler('Dieser Kartenscanner wurde ohne Google-Zugang gebaut. Bitte die exe aus dem GitHub-Release nehmen.')
    return cid, sec


# ----------------------------------------------------------------------
# Token auf dem PC
# ----------------------------------------------------------------------

def _dpapi(data, protect):
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    inp, out = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    crypt = ctypes.windll.crypt32
    fn = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    if not fn(ctypes.byref(inp), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError('DPAPI: %d' % ctypes.GetLastError())
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def _security(args, stdin=None):
    r = subprocess.run(['/usr/bin/security'] + args, input=stdin, capture_output=True, text=True, timeout=30)
    if r.returncode or r.stderr.strip():
        raise OSError('Schlüsselbund: ' + (r.stderr or r.stdout).strip()[:200])
    return r.stdout


KEYCHAIN = ['-s', 'Kartenscanner', '-a', 'google']


def verschluesseln(text):
    if os.name == 'nt':
        return 'dpapi:' + base64.b64encode(_dpapi(text.encode('utf-8'), True)).decode('ascii')
    if sys.platform == 'darwin':
        if not re.fullmatch(r'[\w./~+=-]+', text):  # in `security -i` wird quotiert; Google-Tokens haben nur diese Zeichen
            raise ValueError('Token mit unerwarteten Zeichen')
        # über `security -i` (Befehl auf stdin), damit das Token nie in der Prozessliste steht; Einträge, die `security`
        # anlegt, liest es danach ohne Rückfrage wieder
        _security(['-i'], 'add-generic-password -U %s -w "%s"\n' % (' '.join(KEYCHAIN), text))
        return 'schluesselbund:'
    return 'klar:' + text  # shortcut: unter Linux (Tests, Entwicklung) unverschlüsselt; gebaut wird nur für Windows und Mac


def entschluesseln(s):
    art, _, rest = str(s or '').partition(':')
    if art == 'klar':
        return rest
    if art == 'dpapi':
        return _dpapi(base64.b64decode(rest), False).decode('utf-8')
    if art == 'schluesselbund':
        return _security(['find-generic-password'] + KEYCHAIN + ['-w']).strip()
    raise ValueError('unbekanntes Format')


# ----------------------------------------------------------------------
# Anmeldung
# ----------------------------------------------------------------------

def _post_token(post, data):
    try:
        r = post(TOKEN, data=data, timeout=30)
    except requests.RequestException as e:
        raise Fehler('Google ist nicht erreichbar (%s).' % type(e).__name__) from e
    try:
        tok = r.json()
    except ValueError:
        tok = {}
    if r.status_code >= 400 or not tok.get('access_token'):
        if tok.get('error') == 'invalid_grant':
            raise Fehler('Die Google-Anmeldung gilt nicht mehr (abgemeldet oder Zugriff entzogen). Bitte oben neu anmelden.')
        raise Fehler('Google hat die Anmeldung abgelehnt (%s).' % (tok.get('error') or 'HTTP %d' % r.status_code))
    return tok


class Anmeldung:
    """start() -> Adresse für den Browser; fertig(Rückleitung) -> (Refresh-Token, Datei-ID). Es gilt nur die letzte."""

    def __init__(self, redirect, post=requests.post):
        self.redirect, self.post = redirect, post
        self._offen = {}

    def start(self):
        cid, _ = client()
        state, verifier = secrets.token_urlsafe(16), secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).rstrip(b'=').decode('ascii')
        self._offen = {state: verifier}
        q = {'client_id': cid, 'redirect_uri': self.redirect, 'response_type': 'code', 'scope': SCOPE,
             'access_type': 'offline', 'prompt': 'consent', 'trigger_onepick': 'true', 'mimetypes': SHEET_MIME,
             'state': state, 'code_challenge': challenge, 'code_challenge_method': 'S256'}
        return AUTH + '?' + urllib.parse.urlencode(q)

    def fertig(self, params):
        verifier = self._offen.pop(params.get('state') or '', None)
        if not verifier:
            raise Fehler('Diese Anmeldung ist abgelaufen. Bitte im Kartenscanner noch einmal „Mit Google anmelden“.')
        if params.get('error'):
            raise Fehler('Anmeldung abgebrochen (%s).' % params['error'])
        ids = [x for x in (params.get('picked_file_ids') or '').split(',') if x]
        if not ids or not params.get('code'):
            raise Fehler('Keine Tabelle ausgewählt. Bitte noch einmal anmelden und deine Sammlung wählen.')
        cid, sec = client()
        tok = _post_token(self.post, {'client_id': cid, 'client_secret': sec, 'code': params['code'],
                                      'code_verifier': verifier, 'grant_type': 'authorization_code',
                                      'redirect_uri': self.redirect})
        if not tok.get('refresh_token'):
            raise Fehler('Google hat keinen dauerhaften Zugang geschickt. Bitte noch einmal anmelden.')
        return tok['refresh_token'], ids[0]


def abmelden(refresh, post=requests.post):
    """Zugang bei Google zurückgeben; ohne Netz egal, das Token ist auf dem PC dann trotzdem weg"""
    try:
        post(REVOKE, data={'token': refresh}, timeout=15)
    except requests.RequestException:
        pass


# ----------------------------------------------------------------------
# Briefkasten
# ----------------------------------------------------------------------

class Tabelle:
    def __init__(self, refresh, datei, http=None, sleep=time.sleep):
        self.refresh, self.datei = refresh, datei
        self.http = http or requests.Session()
        self.sleep = sleep
        self.lock = threading.Lock()
        self._token, self._bis = None, 0
        self.wartend = 0   # Anfragen, die schon länger als WARTEN_AB auf das Sheet warten

    def _access(self):
        with self.lock:
            if not self._token or time.time() > self._bis - 60:
                cid, sec = client()
                tok = _post_token(self.http.post, {'client_id': cid, 'client_secret': sec, 'refresh_token': self.refresh,
                                                   'grant_type': 'refresh_token'})
                self._token, self._bis = tok['access_token'], time.time() + int(tok.get('expires_in') or 3600)
            return self._token

    def _api(self, method, rng, suffix='', **kw):
        url = API + self.datei + '/values/' + urllib.parse.quote(EINGANG + '!' + rng) + suffix
        try:
            r = getattr(self.http, method)(url, headers={'Authorization': 'Bearer ' + self._access()}, timeout=60, **kw)
        except requests.RequestException as e:
            raise Fehler('Google ist nicht erreichbar (%s).' % type(e).__name__) from e
        if r.status_code == 429:
            raise _Bremse()
        if r.status_code == 400 and 'Unable to parse range' in r.text:
            raise Fehler(ALT)
        if r.status_code in (401, 403, 404):
            raise Fehler('Kein Zugriff auf die gewählte Tabelle (HTTP %d). Gibt es sie noch? Bitte oben „Andere Tabelle '
                         'wählen“.' % r.status_code)
        if r.status_code >= 400:
            raise Fehler('Google hat die Anfrage abgelehnt (HTTP %d).' % r.status_code)
        return r.json()

    def _antwort(self, rid, rng):
        """Zeilen 'antwort' dieser Anfrage, nach Teil sortiert, oder None, solange nicht alle da sind"""
        rows = self._api('get', rng, params={'valueRenderOption': 'UNFORMATTED_VALUE'}).get('values') or []
        mine = sorted((r for r in rows if len(r) >= 4 and r[0] == rid and r[1] == 'antwort'), key=lambda r: int(r[2]))
        return mine if mine and len(mine) >= int(mine[0][3]) else None

    def call(self, aktion, timeout=ZEITLIMIT, **data):
        rid = 'r' + secrets.token_hex(12)
        text = json.dumps(dict(data, aktion=aktion), ensure_ascii=False)
        teile = [text[i:i + STUECK] for i in range(0, len(text), STUECK)]
        now = int(time.time() * 1000)
        rows = [[rid, 'anfrage', i + 1, len(teile), now, '~' + t] for i, t in enumerate(teile)]
        try:
            self._api('post', 'A:F', ':append', params={'valueInputOption': 'RAW', 'insertDataOption': 'INSERT_ROWS'},
                      json={'values': rows})
        except _Bremse:
            raise Fehler('Google meldet gerade zu viele Anfragen. Bitte gleich noch einmal.') from None
        start, pause, lang = time.time(), 1.0, False
        try:
            while True:
                self.sleep(pause)
                pause = min(pause * 1.25, NACHSEHEN)
                if not lang and time.time() - start > WARTEN_AB:
                    lang = True
                    with self.lock:
                        self.wartend += 1
                if time.time() - start > timeout:
                    raise Fehler('Das Sheet hat nicht geantwortet. Lief in der Tabelle schon einmal Pokémon > Karten '
                                 'erfassen (das richtet die Auslöser ein)? Die Anfrage bleibt im Sheet liegen und wird '
                                 'später noch erledigt.')
                try:
                    if self._antwort(rid, 'A:D') is None:   # erst nur die schmalen Spalten
                        continue
                    teile = self._antwort(rid, 'A:F')
                except _Bremse:
                    pause = 10.0
                    continue
                if teile:
                    break
        finally:
            if lang:
                with self.lock:
                    self.wartend -= 1
        try:
            res = json.loads(''.join(str(r[5])[1:] for r in teile))
        except (ValueError, IndexError):
            raise Fehler('Die Antwort des Sheets war unlesbar.') from None
        if not res.get('ok'):
            raise Fehler(res.get('fehler') or 'Das Sheet hat die Anfrage abgelehnt.')
        return res

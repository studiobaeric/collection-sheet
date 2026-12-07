"""Verbindung zum Sheet (#70): eine eigene Bereitstellung der Web-App (Ausführen als ich, Zugriff „Jeder“), geschützt
durch ein Geheimnis. Beides steht im Verbindungscode, den das Sheet unter Pokémon > Kartenscanner verbinden zeigt:
https://script.google.com/macros/s/…/exec#k=GEHEIMNIS

Jede Anfrage ist ein POST mit JSON {code, aktion, …}; die Antwort ist JSON {ok: true, …} oder {ok: false, fehler}.
Google leitet einen POST an /exec auf eine zweite Adresse um, requests folgt ihr von selbst (als GET).
"""
import re

import requests

URL_RE = re.compile(r'^https://script\.google\.com/(?:a/[^/\s]+/)?macros/s/[\w-]+/exec$')


class Fehler(Exception):
    """Das Sheet ist nicht erreichbar oder hat abgelehnt (Text für die PC-Seite)"""


def parse(code):
    """Verbindungscode -> (Adresse, Geheimnis); Fehler, wenn er nicht so aussieht"""
    url, _, secret = str(code or '').strip().partition('#k=')
    if not URL_RE.match(url) or len(secret) < 16:
        raise Fehler('Das ist kein Verbindungscode. Bitte im Sheet unter Pokémon > Kartenscanner verbinden kopieren.')
    return url, secret


class Tabelle:
    def __init__(self, code, post=requests.post):
        self.url, self.secret = parse(code)
        self.post = post

    def call(self, aktion, timeout=120, **data):
        try:
            r = self.post(self.url, json=dict(data, code=self.secret, aktion=aktion), timeout=timeout)
        except requests.RequestException as e:
            raise Fehler('Das Sheet ist nicht erreichbar (%s).' % type(e).__name__) from e
        try:
            res = r.json()
        except ValueError:
            # eine Google-Seite statt JSON: meist eine Anmeldeseite, weil die Bereitstellung nicht „Jeder“ erlaubt
            raise Fehler('Das Sheet antwortet nicht wie erwartet (HTTP %d). Ist die Bereitstellung auf Zugriff „Jeder“ '
                         'gestellt?' % r.status_code) from None
        if not res.get('ok'):
            raise Fehler(res.get('fehler') or 'Das Sheet hat die Anfrage abgelehnt.')
        return res

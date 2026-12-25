'use strict';
/**
 * Prüft das Ziehen von Ecken auf der PC-Seite des Kartenscanners (server/scanner/static/pc.html, #94) in Chromium mit
 * nachgebauter Schnittstelle, deren Erkennung („umriss“) 1,5 s braucht: Eine gezogene Ecke bleibt sofort, wo sie
 * losgelassen wurde, auch während der Erkennung gezogene Ecken bleiben, an den Scanner geht je Karte das zuletzt gezogene
 * Rechteck, und eine ältere Antwort beim Neuladen der Seite setzt die Rechtecke nicht zurück.
 *
 * Aufruf: NODE_PATH="$(npm root -g)" node tools/pc-ecken.js [pc.html]
 * Braucht Playwright mit Chromium (nicht in package.json, weil nur nach Änderungen an der PC-Seite nötig).
 * Exit 1, wenn eine Prüfung fehlschlägt.
 */
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const html = fs.readFileSync(process.argv[2] || path.join(__dirname, '..', 'server', 'scanner', 'static', 'pc.html'), 'utf8');
const ok = (c, m) => { console.log((c ? 'ok   ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const RECOGNIZE_MS = 1500;
const near = (a, b) => a.every((p, c) => Math.abs(p[0] - b[c][0]) < 0.002 && Math.abs(p[1] - b[c][1]) < 0.002);

const box = (x) => [[x, 0.05], [x + 0.28, 0.05], [x + 0.28, 0.33], [x, 0.33]];
const cand = { id: 'sv1-7', name: 'Karte 7', localId: '7', setId: 'sv1', setName: 'Karmesin', official: 198, image: '', score: 0.9 };
const card = (x) => ({ quad: box(x), bild: '', nummer: '7/198', kandidaten: [cand], wahl: 0, eigene: null, sprache: 'DE', variante: 'base',
  zustand: '', weg: false, neuesExemplar: false, exemplar: '', unsicher: false, info: { aktion: 'neu' }, gewaehlt: cand });
const page = { id: 's1', lauf: 'l1', ordner: 'R', nr: 1, status: 'bereit', aenderung: 0, breite: 600, hoehe: 800, foto: 1, fehler: '',
  art: 'neu', modus: null, zuordnen: true, faecher: 9, karten: [card(0.02), card(0.35), card(0.68)] };
const zustand = () => ({ bereit: true, status: '', verbunden: true, wartet: false, anmeldung: true, tabelle: 'Test', tabelleFehler: '',
  handy: 'https://127.0.0.1:8766/?k=x', handyAlle: ['https://127.0.0.1:8766/?k=x'],
  laeufe: [{ id: 'l1', art: 'neu', modus: null, ordner: 'R', faecher: 9, seiten: 1, status: 'offen', fertig: false, fehler: '', zuordnen: true, ort: '',
    seitenListe: [{ id: 's1', nr: 1, status: 'bereit', karten: 3, aenderung: page.aenderung, unsicher: 0, doppelt: null, fehler: '' }] }] });

(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1500, height: 900 } });
  const errs = [], sent = [];
  let slowPage = 0;  // so viele ms wartet die nächste Antwort auf „seite“ (eine ältere Antwort, die nach dem Ziehen ankommt)
  p.on('pageerror', (e) => errs.push(e.message));
  await p.route('**/*', async (r) => {
    const u = new URL(r.request().url());
    if (u.pathname.startsWith('/bild/')) return r.fulfill({ status: 404, body: '' });
    if (!u.pathname.startsWith('/api/')) return r.fulfill({ contentType: 'text/html', body: u.pathname === '/' ? html : '' });
    const n = u.pathname.slice(5), d = JSON.parse(r.request().postData() || '{}');
    let body = {};
    if (n === 'zustand') body = zustand();
    else if (n === 'seite') {
      const snap = JSON.parse(JSON.stringify(page));
      if (slowPage) { const ms = slowPage; slowPage = 0; await new Promise((res) => setTimeout(res, ms)); }
      body = snap;
    } else if (n === 'umriss') {
      sent.push(d.quad);
      await new Promise((res) => setTimeout(res, RECOGNIZE_MS));
      page.karten[d.i].quad = d.quad;
      page.aenderung++;
      body = { i: d.i };
    }
    return r.fulfill({ contentType: 'application/json', body: JSON.stringify(Object.assign({ ok: true }, body)) });
  });
  await p.goto('http://kartenscanner.test/');
  await p.waitForSelector('#hd2', { timeout: 10000 });
  const quad = (i) => p.evaluate((n) => document.querySelector('#poly' + n).getAttribute('points').split(' ').map((s) => s.split(',').map(Number)), i);
  const svg = async () => p.$eval('#photoSvg', (el) => { const r = el.getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; });
  // Ecke c der gewählten Karte an die Stelle (Anteil von Breite und Höhe des Fotos) ziehen
  const drag = async (c, to) => {
    const h = await (await p.$('#hd' + c)).boundingBox();
    const [x0, y0] = [h.x + h.width / 2, h.y + h.height / 2], [sx, sy, sw, sh] = await svg();
    const [x1, y1] = [sx + to[0] * sw, sy + to[1] * sh];
    await p.mouse.move(x0, y0);
    await p.mouse.down();
    for (let k = 1; k <= 8; k++) await p.mouse.move(x0 + (x1 - x0) * k / 8, y0 + (y1 - y0) * k / 8);
    await p.mouse.up();
  };

  const want = box(0.02);
  want[2] = [0.36, 0.38];
  await drag(2, want[2]);
  ok(near(await quad(0), want), 'Ecke bleibt sofort, wo sie losgelassen wurde');
  await p.waitForTimeout(300);
  ok(near(await quad(0), want), 'auch während der Erkennung');
  want[1] = [0.33, 0.02];
  await drag(1, want[1]);
  ok(near(await quad(0), want), 'zweite Ecke während der Erkennung gezogen: bleibt, die erste auch');
  want[3] = [0.0, 0.36];
  await drag(3, want[3]);
  ok(near(await quad(0), want), 'dritte Ecke ebenso');
  await p.waitForTimeout(3 * RECOGNIZE_MS + 800);
  ok(near(await quad(0), want), 'nach der Erkennung: alle drei Ecken, wie gezogen');
  ok(sent.length === 2 && near(sent[1], want), 'an den Scanner: erst die erste Ecke, dann nur das letzte Rechteck (' + sent.length + ' Anfragen)');
  ok(near(page.karten[0].quad, want), 'der Scanner hat das gezogene Rechteck');

  // Eine Antwort auf „seite“, die vor dem Ziehen angefragt wurde und danach ankommt, setzt die Ecke nicht zurück
  page.aenderung++;  // die Seite hat sich geändert: der nächste Abgleich lädt sie neu
  slowPage = 2500;
  await p.waitForTimeout(1700);  // der Abgleich (alle 1,5 s) fragt die Seite an, die Antwort kommt erst in 2,5 s
  const again = want.map((q) => q.slice());
  again[0] = [0.06, 0.08];
  await drag(0, again[0]);
  await p.waitForTimeout(2600);
  ok(near(await quad(0), again), 'ältere Antwort beim Neuladen setzt die gezogene Ecke nicht zurück');
  await p.waitForTimeout(2 * RECOGNIZE_MS + 800);
  ok(near(await quad(0), again) && near(page.karten[0].quad, again), 'danach beim Scanner und auf der Seite gleich');
  ok(!errs.length, 'keine Fehler auf der Seite' + (errs.length ? ': ' + errs.join(' | ') : ''));
  await b.close();
})();

'use strict';
/**
 * Prüft die Strom-Logik der Handy-Seite des Kartenscanners (server/scanner/static/handy.html, #85) in Chromium mit
 * künstlicher Kamera und nachgebauter PC-Schnittstelle: Livebild höchstens Full HD, Foto in voller Auflösung (mit und
 * ohne ImageCapture), Malmodus nur auf Wunsch und wieder aus, Pause nach Leerlauf, Wecken durch Tippen, Auslöser,
 * Kamerawechsel und Anfrage vom PC, gewählte Kamera (#79).
 *
 * Aufruf: NODE_PATH="$(npm root -g)" node tools/handy-strom.js [handy.html]
 * Braucht Playwright mit Chromium (nicht in package.json, weil nur nach Änderungen an der Handy-Seite nötig).
 * Exit 1, wenn eine Prüfung fehlschlägt. Echte Handys ersetzt es nicht: Die künstliche Kamera kann bis 3840 breit.
 */
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const html = fs.readFileSync(process.argv[2] || path.join(__dirname, '..', 'server', 'scanner', 'static', 'handy.html'), 'utf8');
const ok = (c, m) => { console.log((c ? 'ok   ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const IDLE = 'live.active = Date.now() - 3 * 60 * 1000';  // so lange schon nichts passiert: mehr als IDLE_MS

(async () => {
  const b = await chromium.launch({ args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] });
  const p = await (await b.newContext({ permissions: ['camera'] })).newPage();
  const calls = {};
  const errs = [];
  let wantReq = false;
  p.on('pageerror', (e) => errs.push(e.message));
  await p.route('**/*', (r) => {
    const u = new URL(r.request().url());
    if (!u.pathname.startsWith('/api/')) return r.fulfill({ contentType: 'text/html', body: html });
    const n = u.pathname.slice(5);
    calls[n] = (calls[n] || 0) + 1;
    const body = {
      start: { verbunden: true, offen: [], faecher: [4, 9, 12] },
      vorschau: { umrisse: [], unscharf: false },
      status: { modus: 'lose', seitenListe: [], anfragen: wantReq ? [{ id: 'r1', text: 'Nahaufnahme: x', art: 'nah' }] : [], andere: [] },
      anfragen: { anfragen: [] }
    }[n] || {};
    return r.fulfill({ contentType: 'application/json', body: JSON.stringify(Object.assign({ ok: true }, body)) });
  });
  const pause = async () => { await p.evaluate(IDLE); await p.waitForTimeout(800); };
  const state = () => p.evaluate(() => ({ paused: getComputedStyle($('paused')).display, stream: !!st.stream, painted: $('screen').width }));

  await p.goto('https://handy.test/?k=abc');
  await p.evaluate(() => enterRun({ id: 'L1', art: 'lose' }));
  await p.waitForTimeout(2500);
  const a = await p.evaluate(() => ({ vw: $('video').videoWidth, painted: $('screen').width, btn: getComputedStyle($('blackBtn')).display, text: $('blackBtn').textContent }));
  ok(a.vw > 0 && a.vw <= 1920, 'Livebild höchstens 1920 breit: ' + a.vw);
  ok(a.painted === 0, 'ohne Wunsch kein Malen');
  ok(a.btn === 'block' && a.text === 'Kein Kamerabild? Hier tippen', 'Knopf „Kein Kamerabild?“ nach dem Start');
  ok(calls.vorschau > 5, 'Vorschau läuft: ' + calls.vorschau + ' in 2,5 s');

  const ph = await p.evaluate(async () => [(await createImageBitmap(await fullPhoto($('video')))).width, $('video').videoWidth]);
  ok(ph[0] > ph[1], 'Foto mit ImageCapture größer als das Livebild: ' + ph.join(' > '));
  const ph2 = await p.evaluate(async () => {  // iPhone-Weg: Video kurz hoch, danach wieder klein
    st.ic = null;
    st.photo = { imageWidth: 4096, imageHeight: 3072 };
    return (await createImageBitmap(await fullPhoto($('video')))).width;
  });
  await p.waitForTimeout(800);
  ok(ph2 > 1920, 'Foto ohne ImageCapture in voller Größe: ' + ph2);
  ok(await p.evaluate(() => $('video').videoWidth) <= 1920, 'danach wieder Livebild klein');

  await p.click('#blackBtn', { timeout: 2000 });
  await p.waitForTimeout(500);
  const m = await p.evaluate(() => [$('screen').width, localStorage.getItem(PAINT_KEY), getComputedStyle($('blackBtn')).display]);
  ok(m[0] > 0 && m[1] === '1' && m[2] === 'none', 'Tippen: Malmodus an und gemerkt: ' + m.join(', '));

  await p.evaluate(() => { window.sigDiff = () => 0; });  // ab hier bewegt sich nichts mehr
  await pause();
  const d = await p.evaluate(() => ({ paused: getComputedStyle($('paused')).display, stream: !!st.stream, lock: !!st.lock }));
  const v1 = calls.vorschau;
  const s1 = calls.status;
  await p.waitForTimeout(2500);
  ok(d.paused === 'block' && !d.stream && !d.lock, 'Leerlauf: pausiert, Kamera aus, Bildschirm frei: ' + JSON.stringify(d));
  ok(calls.vorschau === v1, 'keine Vorschau in der Pause');
  ok(calls.status > s1, 'Status-Abfrage läuft in der Pause weiter');

  wantReq = true;
  await p.waitForTimeout(3500);
  let s = await state();
  ok(s.paused === 'none' && s.stream && s.painted > 0, 'Anfrage vom PC weckt die Kamera, Malmodus gilt weiter: ' + JSON.stringify(s));

  await pause();
  await p.click('#paused');
  await p.waitForTimeout(1500);
  s = await state();
  ok(s.paused === 'none' && s.stream, 'Tippen weckt die Kamera');

  await pause();
  const app = await p.evaluate(async () => { let opened = false; $('file').click = () => { opened = true; }; await shoot(); return opened; });
  s = await state();
  ok(!app && s.paused === 'none' && s.stream, 'Auslöser in der Pause weckt die Kamera statt der Kamera-App');

  await pause();
  const sw = await p.evaluate(async () => {
    const id = st.track.getSettings().deviceId;
    st.cams = [{ deviceId: id, label: 'Kamera A' }, { deviceId: id, label: 'Kamera B' }];
    try { await nextCam(); return ''; } catch (e) { return e.message; }
  });
  s = await state();
  ok(!sw && s.paused === 'none' && s.stream, 'Kamera wechseln in der Pause ' + sw);

  const vw = await p.evaluate(async () => {  // gewählte Kamera (#79): öffnet über ihre Kennung
    localStorage.setItem(CAM_KEY, st.track.getSettings().deviceId);
    stopStream();
    await startCam();
    await new Promise((r) => setTimeout(r, 800));
    return $('video').videoWidth;
  });
  ok(vw > 0 && vw <= 1920, 'gewählte Kamera: Livebild höchstens 1920 breit: ' + vw);

  const back = await p.evaluate(() => [getComputedStyle($('blackBtn')).display, $('blackBtn').textContent]);
  ok(back[0] === 'block' && back[1] === 'Kamerabild normal zeigen', 'im Malmodus bietet der Knopf den Weg zurück: ' + back.join(', '));
  await p.click('#blackBtn', { timeout: 2000 });
  const v2 = calls.vorschau;
  await p.waitForTimeout(800);
  const off = await p.evaluate(() => [$('screen').width, localStorage.getItem(PAINT_KEY)]);
  ok(off[0] === 0 && off[1] === null && calls.vorschau > v2, 'Tippen: Malmodus aus, Vorschau läuft weiter: ' + off.join(', '));

  await pause();
  await p.evaluate(() => show('start'));
  s = await state();
  ok(s.paused === 'none' && !s.stream, 'Verlassen räumt Kamera und Pause auf');
  ok(errs.length === 0, 'keine Fehler auf der Seite ' + errs.join(' | '));
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });

'use strict';
/**
 * Kartenscanner am PC (#70, #81), Seite des Sheets: Der PC legt Anfragen als Zeilen ins Blatt Kartenscanner-Eingang
 * (wie per Sheets-API), onChange bzw. der 5-Minuten-Auslöser beantwortet sie (hallo, bestand, seite, suche, uebersetzen).
 * Dazu die Spalte „Ordner“: Exemplare werden nur innerhalb desselben Ordners zusammengelegt (Hinzufügen, Bearbeiten,
 * Reparatur).
 * Start: node test_scanner.js
 */
const H = require('./harness2');
const t = H.runner('test_scanner');
const ok = t.ok, eq = t.eq;
const J = x => JSON.stringify(x);

function setup() {
  const env = H.createEnv({});
  env.ctx.setupAll_();
  return env;
}

let nr = 0;
/** Anfrage wie der PC: Zeilen in den Eingang (chunk: Stücklänge), onChange, Antwort aus den Zeilen -> Objekt */
const post = (env, body, chunk) => {
  const sh = env.ss.getSheetByName('Kartenscanner-Eingang');
  const id = 'r' + (++nr);
  const text = typeof body === 'string' ? body : J(body);
  const n = chunk ? Math.ceil(text.length / chunk) : 1;
  for (let i = 0; i < n; i++) sh.appendRow([id, 'anfrage', i + 1, n, Date.now(), '~' + (chunk ? text.slice(i * chunk, (i + 1) * chunk) : text)]);
  env.ctx.beiStrukturAenderung({ changeType: 'EDIT' });
  const rows = sh.getDataRange().getValues().filter(r => r[0] === id);
  if (rows.some(r => r[1] !== 'antwort')) throw new Error('Anfrage nicht beantwortet');
  return JSON.parse(rows.sort((x, y) => x[2] - y[2]).map(r => String(r[5]).slice(1)).join(''));
};
const rowsOf = (env, id) => env.data().filter(r => r.id === id).map(r => [r.variant, r.cond, r.extras.Ordner || '', r.count]);

t.section('Eingang und Auslöser');
const env = setup();
const c = env.ctx;
const inbox = env.ss.getSheetByName('Kartenscanner-Eingang');
ok('Blatt Kartenscanner-Eingang angelegt und versteckt', inbox && inbox.isSheetHidden() && inbox.getRange(1, 1, 1, 6).getValues()[0].join() === 'ID,Art,Teil,Teile,Zeit,Text');
ok('Auslöser: onChange und alle 5 Minuten', ['beiStrukturAenderung', 'kartenscannerEingang'].every(f => env.triggers.some(x => x.fn === f)), env.triggers.map(x => x.fn));
c.onOpen();
ok('kein Menüpunkt Kartenscanner verbinden mehr', !env.ui.menus[0].items.some(x => /Kartenscanner/.test(x[0])), env.ui.menus[0].items);
ok('kein doPost mehr', typeof c.doPost === 'undefined');
const lang = post(env, { aktion: 'hallo', pad: 'x'.repeat(250) }, 100);
ok('Anfrage in drei Stücken', lang.ok && lang.tabelle === 'Pokémon-Sammlung', lang);
const sh0 = inbox.getLastRow();
inbox.appendRow(['rTeil', 'anfrage', 1, 2, Date.now(), '~{"aktion":']);
c.kartenscannerEingang();
ok('unvollständige Anfrage wartet', inbox.getDataRange().getValues().filter(r => r[0] === 'rTeil').length === 1 && inbox.getLastRow() === sh0 + 1);
inbox.appendRow(['rAlt', 'antwort', 1, 1, Date.now() - 3 * 60 * 1000, '~{}']);
inbox.getRange(sh0 + 1, 5).setValue(Date.now() - 2 * 60 * 60 * 1000);
c.kartenscannerEingang();
const ids = inbox.getDataRange().getValues().slice(1).map(r => r[0]);
ok('Altes weggeräumt: Antwort nach 2 Min., Anfrage nach 1 Std.', !ids.includes('rAlt') && !ids.includes('rTeil'), ids);

t.section('Anfragen des PCs');
const hallo = post(env, { aktion: 'hallo' });
ok('hallo: Tabelle und Version', hallo.ok && hallo.tabelle === 'Pokémon-Sammlung' && hallo.version === env.run('TOOL_VERSION'), hallo);
ok('unlesbar: abgelehnt', /Unlesbare Anfrage/.test(post(env, 'kein json').fehler));
ok('unbekannte Aktion', /Unbekannte Anfrage/.test(post(env, { aktion: 'gibtsnicht' }).fehler));
const suche = post(env, { aktion: 'suche' });
ok('suche: Quelltext der Browsersuche', suche.ok && /^\(function \(\) \{/.test(suche.quelltext) && /searchFlow_/.test(suche.quelltext));
ok('uebersetzen: Antwort', post(env, { aktion: 'uebersetzen', name: 'Glurak' }).ok === true);

env.uiCall('addCard', { id: 'swsh3-025', lang: 'de', variant: 'base', qty: 2 });
env.uiCall('addCard', { id: 'base1-4', lang: 'de', variant: 'base', qty: 1 });
env.uiCall('addFreeCard', { name: 'Eigenbau', setName: 'Privat', number: '1' });
let best = post(env, { aktion: 'bestand' });
const e25 = best.rows.find(r => r.id === 'swsh3-025');
ok('bestand: nur Karten von tcgdex, mit Anzahl und ohne Ordner', best.ok && best.rows.length === 2 && e25.count === 2 && e25.ordner === '' &&
  e25.lang === 'DE' && e25.variant === 'normal' && e25.name === 'Glurak' && e25.img !== '', best.rows);

t.section('Seite übernehmen');
const seite = (rid, ops) => post(env, { aktion: 'seite', rid, ops });
let r1 = seite('p1', [{ op: 'zuordnen', eid: e25.eid, ordner: 'Rot' }]);
ok('zuordnen: ein Stück abgeteilt, Spalte Ordner angelegt', r1.ok && J(rowsOf(env, 'swsh3-025')) === J([['normal', '', '', 1], ['normal', '', 'Rot', 1]]) &&
  /1 vorhandene zugeordnet/.test(r1.meldung), [r1, rowsOf(env, 'swsh3-025')]);
ok('Antwort hat den neuen Bestand', r1.rows.filter(r => r.id === 'swsh3-025').map(r => r.ordner + r.count).sort().join() === '1,Rot1', r1.rows);
const n0 = env.data().length;
const again = seite('p1', [{ op: 'zuordnen', eid: e25.eid, ordner: 'Rot' }]);
ok('dieselbe Seite noch einmal: nichts doppelt, gleiche Meldung', again.ok && env.data().length === n0 && again.meldung === r1.meldung &&
  J(rowsOf(env, 'swsh3-025')) === J([['normal', '', '', 1], ['normal', '', 'Rot', 1]]));

const r2 = seite('p2', [
  { op: 'neu', id: 'swsh3-136', variant: 'base', cond: 'NM', lang: 'DE', ordner: 'Rot' },
  { op: 'neu', id: 'old9-007', variant: 'base', cond: '', lang: 'EN', ordner: 'Rot' },
  { op: 'neu', id: 'swsh3-025', variant: 'reverse', cond: '', lang: 'DE', ordner: '' }
]);
const d136 = env.data().find(r => r.id === 'swsh3-136');
const d7 = env.data().find(r => r.id === 'old9-007');
const rev = env.data().find(r => r.id === 'swsh3-025' && r.variant === 'reverse');
ok('neu: deutsche Daten, Preis aus den englischen, Ordner', r2.ok && d136.name === 'Glurak' && d136.source === 'de' && d136.price === 1.5 &&
  d136.cond === 'NM' && d136.extras.Ordner === 'Rot' && d136.count === 1 && d136.origin === 'Hand', [r2, d136]);
ok('neu: nur englisch bei tcgdex', d7.name === 'Mewtwo' && d7.source === 'en-Ersatz' && d7.lang === 'EN' && d7.extras.Ordner === 'Rot', d7);
ok('neu: Reverse mit Holo-Preis, ohne Ordner (lose Karte)', rev && rev.price === 3.25 && rev.extras.Ordner === '', rev);
ok('neu: Set-Datum und Meldung', d136.setDate === '2020-08-14' && /3 Karten neu/.test(r2.meldung), [d136.setDate, r2.meldung]);
const rot = env.data().find(r => r.id === 'swsh3-025' && r.variant === 'normal' && r.extras.Ordner === 'Rot');
const lose = env.data().find(r => r.id === 'swsh3-025' && r.variant === 'normal' && r.extras.Ordner === '');
const r3 = seite('p3', [{ op: 'zuordnen', eid: lose.eid, ordner: 'Rot' }]);
ok('zuordnen des letzten Stücks: legt mit dem Stück im selben Ordner zusammen', r3.ok &&
  J(rowsOf(env, 'swsh3-025').filter(x => x[0] === 'normal')) === J([['normal', '', 'Rot', 2]]) && !env.data().some(r => r.eid === lose.eid), rowsOf(env, 'swsh3-025'));

t.section('Abschluss einer Aktualisierung');
const r4 = seite('lauf1', [{ op: 'ohneOrdner', eid: rot.eid }, { op: 'entfernen', eid: d7.eid }]);
ok('ohneOrdner und entfernen', r4.ok && J(rowsOf(env, 'swsh3-025').filter(x => x[0] === 'normal')) === J([['normal', '', 'Rot', 1], ['normal', '', '', 1]]) &&
  env.data().find(r => r.id === 'old9-007').count === 0 && /1 jetzt ohne Ordner, 1 entfernt/.test(r4.meldung), [r4.meldung, rowsOf(env, 'swsh3-025')]);
best = post(env, { aktion: 'bestand' });
ok('Stück mit 0 fehlt im Bestand', !best.rows.some(r => r.id === 'old9-007'));

t.section('Alles oder nichts');
const snap = J(env.data());
const stale = (label, ops, re) => {
  const r = seite('x' + label.length + Math.random(), ops);
  ok(label, r.ok === false && (re || /hat sich inzwischen geändert/).test(r.fehler) && J(env.data()) === snap, r);
};
stale('zuordnen eines Stücks, das schon einen Ordner hat', [{ op: 'zuordnen', eid: rot.eid, ordner: 'Blau' }]);
stale('ohneOrdner eines Stücks ohne Ordner', [{ op: 'neu', id: 'swsh3-136', variant: 'base', cond: '', lang: 'DE', ordner: 'Blau' },
  { op: 'ohneOrdner', eid: rev.eid }]);
stale('mehr Stücke als da sind', [{ op: 'entfernen', eid: rev.eid }, { op: 'entfernen', eid: rev.eid }]);
stale('unbekannte Eintrag-ID', [{ op: 'entfernen', eid: 'gibtsnicht' }]);
stale('unbekannter Vorgang', [{ op: 'loeschen', eid: rev.eid }], /Unbekannter Vorgang/);
stale('Karte, die es bei tcgdex nicht gibt', [{ op: 'neu', id: 'xx-1', variant: 'base', cond: '', lang: 'DE', ordner: '' }], /gibt es bei tcgdex nicht/);
env.fetchFail = url => (/cards\/sv1-1$/.test(url) ? 'throw' : null);
env.DB['de/cards/sv1-1'] = H.card('sv1-1', 'de');
stale('tcgdex nicht erreichbar', [{ op: 'neu', id: 'sv1-1', variant: 'base', cond: '', lang: 'DE', ordner: '' }], /tcgdex nicht erreichbar/);
env.fetchFail = null;
ok('ohne Kennung oder Karten: abgelehnt', /ohne Kennung/.test(seite('', [{ op: 'entfernen', eid: rev.eid }]).fehler) && /ohne Karten/.test(seite('y', []).fehler));

t.section('Zusammenlegen nur im selben Ordner');
const b4 = env.data().find(r => r.id === 'base1-4');
seite('p5', [{ op: 'zuordnen', eid: b4.eid, ordner: 'Blau' }]);
env.uiCall('addCard', { id: 'base1-4', lang: 'de', variant: 'base', qty: 1 });
ok('Hinzufügen in der Seitenleiste landet nicht im Ordner', J(rowsOf(env, 'base1-4')) === J([['holo', '', 'Blau', 1], ['holo', '', '', 1]]), rowsOf(env, 'base1-4'));
env.uiCall('addCard', { id: 'base1-4', lang: 'de', variant: 'base', qty: 1 });
ok('… sondern beim Exemplar ohne Ordner', J(rowsOf(env, 'base1-4')) === J([['holo', '', 'Blau', 1], ['holo', '', '', 2]]), rowsOf(env, 'base1-4'));
const loose4 = env.data().find(r => r.id === 'base1-4' && r.extras.Ordner === '');
env.uiCall('editEntry', loose4.eid, { cond: 'NM' }, 1);
const blau4 = env.data().find(r => r.id === 'base1-4' && r.extras.Ordner === 'Blau');
env.uiCall('editEntry', blau4.eid, { cond: 'NM' });
ok('Bearbeiten: gleicher Zustand, anderer Ordner bleibt getrennt', J(rowsOf(env, 'base1-4')) === J([['holo', 'NM', 'Blau', 1], ['holo', '', '', 1], ['holo', 'NM', '', 1]]),
  rowsOf(env, 'base1-4'));
const nm = env.data().find(r => r.id === 'base1-4' && r.cond === 'NM' && r.extras.Ordner === '');
env.uiCall('editEntry', nm.eid, { cond: '' });
ok('Bearbeiten: im selben Ordner wird zusammengelegt', J(rowsOf(env, 'base1-4')) === J([['holo', 'NM', 'Blau', 1], ['holo', '', '', 2]]), rowsOf(env, 'base1-4'));
env.uiCall('editEntry', blau4.eid, { extras: { Ordner: '' } });
ok('Ordner von Hand geleert: legt mit dem Exemplar ohne Ordner zusammen', J(rowsOf(env, 'base1-4')) === J([['holo', '', '', 2], ['holo', 'NM', '', 1]]) ||
  J(rowsOf(env, 'base1-4')) === J([['holo', 'NM', '', 1], ['holo', '', '', 2]]), rowsOf(env, 'base1-4'));

// Zeile im Blatt kopiert (ohne Eintrag-ID): die Reparatur legt sie nur im selben Ordner zur vorhandenen
const sh = env.sheet('Daten');
const head = sh.getRange(1, 1, 1, sh.getLastColumn()).getValues()[0];
const oc = head.indexOf('Ordner');
const src = env.data().find(r => r.id === 'base1-4' && r.cond === '');
const copyRow = (ordner) => {
  const v = sh.getRange(src.row, 1, 1, sh.getLastColumn()).getValues()[0].slice();
  v[env.run('COL').eid] = '';
  v[env.run('COL').count] = 1;
  v[oc] = ordner;
  sh.appendRow(v);
  c.withLock_(() => c.afterDataChange_());
};
copyRow('Grün');
ok('Reparatur: anderer Ordner bleibt eigene Zeile', rowsOf(env, 'base1-4').filter(x => x[1] === '').map(x => x[2] + x[3]).sort().join() === '2,Grün1', rowsOf(env, 'base1-4'));
copyRow('');
ok('Reparatur: gleicher Ordner wird eingerechnet', rowsOf(env, 'base1-4').filter(x => x[1] === '').map(x => x[2] + x[3]).sort().join() === '3,Grün1', rowsOf(env, 'base1-4'));

t.section('Weniger Läufe, kein Nachziehen (#86)');
{
  const e = setup();
  const x = e.ctx;
  post(e, { aktion: 'bestand' });
  ok('Zeitprotokoll je Anfrage', e.logs.some(l => /^Kartenscanner bestand, wartete -?\d+ ms, \d+ ms: .*Antwort \d+/.test(l)), e.logs);
  let nach = 0;
  const echt = x.afterEdit_;
  x.afterEdit_ = () => { nach++; };
  x.beiStrukturAenderung({ changeType: 'OTHER' });
  ok('Änderung gleich nach einer Antwort: Sammlung nicht nachgezogen', nach === 0 && e.logs.some(l => l === 'Änderung OTHER vom Kartenscanner: nichts nachzuziehen'), e.logs.slice(-2));
  const box = e.ss.getSheetByName('Kartenscanner-Eingang');
  box.getRange(2, 5, box.getLastRow() - 1, 1).setValues(box.getRange(2, 5, box.getLastRow() - 1, 1).getValues().map(r => [r[0] - 60 * 1000]));
  const locks = e.lock.acquired;
  x.beiStrukturAenderung({ changeType: 'OTHER' });
  ok('ohne Scanner: nachgezogen wie bisher', nach === 1);
  ok('ohne offene Anfrage: wartet nicht auf die Sperre des Eingangs', e.lock.acquired === locks, e.lock.acquired - locks);
  x.afterEdit_ = echt;
}

t.section('Cosmic Holo (#88)');
{
  const e = setup();
  const x = e.ctx;
  const r = post(e, { aktion: 'seite', rid: 'cos1', ops: [{ op: 'neu', id: 'swsh3-025', variant: 'cosmic', cond: 'NM', lang: 'DE', ordner: 'Rot' }] });
  const d = e.data().find(z => z.id === 'swsh3-025');
  ok('Scanner: Variante cosmic mit Holo-Trend', r.ok && d && d.variant === 'cosmic' && d.price === 3.25 && d.extras.Ordner === 'Rot', [r, d]);
  ok('Bestand meldet cosmic', post(e, { aktion: 'bestand' }).rows.some(z => z.id === 'swsh3-025' && z.variant === 'cosmic'));
  e.uiCall('addCard', { id: 'swsh3-025', lang: 'de', variant: 'cosmic', qty: 1 });
  ok('Hinzufügen in der Seitenleiste: Cosmic Holo', J(rowsOf(e, 'swsh3-025')) === J([['cosmic', 'NM', 'Rot', 1], ['cosmic', '', '', 1]]), rowsOf(e, 'swsh3-025'));
  eq('Variante aus Text (Daten, Import)', ['Cosmos Holo', 'cosmic holo', 'Cosmic-Holo'].map(v => x.variantCode_(v)), ['cosmic', 'cosmic', 'cosmic']);
  ok('Preis ohne Holo-Trend: der normale', x.priceFor_({ trend: 1 }, 'cosmic') === 1 && x.priceFor_({ trend: 1, 'trend-holo': 2 }, 'cosmic') === 2);
}

t.section('Stillgelegte Tabelle');
c.settingsSetMany_({ TAKEN_OVER_BY: 'https://docs.google.com/spreadsheets/d/NEU/edit', TAKEN_OVER_AT: '07.12.2026 10:00' });
ok('übernommene Tabelle: Hinweis auf die neue', /übernommen.*Andere Tabelle wählen/.test(post(env, { aktion: 'hallo' }).fehler));

t.done();

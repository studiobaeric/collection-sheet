'use strict';
/**
 * Kartenscanner am PC (#70), Seite des Sheets: Verbinden im Menü (Dialog, Test, Verbindungscode), die Anfragen des PCs
 * über doPost (hallo, bestand, seite, suche, uebersetzen) und die Spalte „Ordner“: Exemplare werden nur innerhalb
 * desselben Ordners zusammengelegt (Hinzufügen, Bearbeiten, Reparatur). Dazu der Schutz der Web-App, sobald eine
 * Bereitstellung auf Zugriff „Jeder“ steht.
 * Start: node test_scanner.js
 */
const H = require('./harness2');
const t = H.runner('test_scanner');
const ok = t.ok, eq = t.eq;
const J = x => JSON.stringify(x);

const URL = 'https://script.google.com/macros/s/AKfycbTEST_scanner-1/exec';

function setup() {
  const env = H.createEnv({});
  env.ctx.setupAll_();
  // die Bereitstellung für den Kartenscanner: ein POST an ihre Adresse läuft durch doPost
  env.http = (url, opt) => {
    if (url !== URL) return undefined;
    if (env.deployHtml) return { code: 200, body: '<html>Anmelden</html>', type: 'text/html' };
    return { code: 200, body: env.ctx.doPost({ postData: { contents: opt.payload } }).getContent(), type: 'application/json' };
  };
  return env;
}

/** Anfrage wie der PC -> Antwort als Objekt */
const post = (env, body) => {
  const out = env.ctx.doPost({ postData: { contents: typeof body === 'string' ? body : J(body) } });
  return JSON.parse(out.getContent());
};
const rowsOf = (env, id) => env.data().filter(r => r.id === id).map(r => [r.variant, r.cond, r.extras.Ordner || '', r.count]);

t.section('Verbinden im Menü');
const env = setup();
const c = env.ctx;
ok('ohne Verbindung: abgelehnt', /Verbindungscode passt nicht/.test(post(env, { code: '', aktion: 'hallo' }).fehler));
c.onOpen();
ok('Menüpunkt Kartenscanner verbinden', env.ui.menus[0].items.some(x => x[1] === 'kartenscannerVerbinden'), env.ui.menus[0].items);
c.kartenscannerVerbinden();
const dlg = env.ui.dialogs[env.ui.dialogs.length - 1];
ok('Dialog mit Anleitung', dlg && dlg.t === 'Kartenscanner verbinden' && /Zugriff: <b>Jeder<\/b>/.test(dlg.h.getContent()) &&
  /scannerVerbinden/.test(dlg.h.getContent()), dlg && dlg.t);
eq('noch nichts gespeichert', env.uiCall('scannerVerbinden', null, false), { url: '', code: '' });
const bad = env.uiCall('scannerVerbinden', 'https://example.com/exec', false);
ok('keine Web-App-URL: Hinweis, nichts gespeichert', /keine Web-App-URL/.test(bad.text) && !bad.ok && !env.props.KARTENSCANNER, bad);
env.deployHtml = true;
const html = env.uiCall('scannerVerbinden', URL, false);
ok('Bereitstellung nicht auf „Jeder“: Test erklärt das, Code steht trotzdem da', !html.ok && /Zugriff „Jeder“/.test(html.text) && html.code.indexOf(URL + '#k=') === 0, html);
env.deployHtml = false;
const res = env.uiCall('scannerVerbinden', ' ' + URL + ' ', false);
const key = res.code.split('#k=')[1];
ok('gespeichert und getestet wie vom PC', res.ok && /Test bestanden/.test(res.text) && res.url === URL && /^[0-9a-f]{64}$/.test(key) &&
  env.httpLog.some(x => x.url === URL && x.method === 'post' && JSON.parse(x.payload).aktion === 'hallo'), res);
ok('Geheimnis in den Skript-Eigenschaften, nicht im Blatt Einstellungen', JSON.parse(env.props.KARTENSCANNER).k === key &&
  !J(env.values('Tool-Einstellungen')).includes(key));
eq('Stand im Dialog', env.uiCall('scannerVerbinden', null, false).code, URL + '#k=' + key);
eq('erneut speichern behält den Code', env.uiCall('scannerVerbinden', URL, false).code, URL + '#k=' + key);

t.section('Anfragen des PCs');
const hallo = post(env, { code: key, aktion: 'hallo' });
ok('hallo: Tabelle und Version', hallo.ok && hallo.tabelle === 'Pokémon-Sammlung' && hallo.version === env.run('TOOL_VERSION'), hallo);
ok('falscher Code: abgelehnt', post(env, { code: key + 'x', aktion: 'hallo' }).ok === false);
ok('unlesbar: abgelehnt', /Unlesbare Anfrage/.test(post(env, 'kein json').fehler));
ok('unbekannte Aktion', /Unbekannte Anfrage/.test(post(env, { code: key, aktion: 'gibtsnicht' }).fehler));
const suche = post(env, { code: key, aktion: 'suche' });
ok('suche: Quelltext der Browsersuche', suche.ok && /^\(function \(\) \{/.test(suche.quelltext) && /searchFlow_/.test(suche.quelltext));
ok('uebersetzen: Antwort', post(env, { code: key, aktion: 'uebersetzen', name: 'Glurak' }).ok === true);

env.uiCall('addCard', { id: 'swsh3-025', lang: 'de', variant: 'base', qty: 2 });
env.uiCall('addCard', { id: 'base1-4', lang: 'de', variant: 'base', qty: 1 });
env.uiCall('addFreeCard', { name: 'Eigenbau', setName: 'Privat', number: '1' });
let best = post(env, { code: key, aktion: 'bestand' });
const e25 = best.rows.find(r => r.id === 'swsh3-025');
ok('bestand: nur Karten von tcgdex, mit Anzahl und ohne Ordner', best.ok && best.rows.length === 2 && e25.count === 2 && e25.ordner === '' &&
  e25.lang === 'DE' && e25.variant === 'normal' && e25.name === 'Glurak' && e25.img !== '', best.rows);

t.section('Seite übernehmen');
const seite = (rid, ops) => post(env, { code: key, aktion: 'seite', rid, ops });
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
best = post(env, { code: key, aktion: 'bestand' });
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

t.section('Web-App und Code');
env.activeUser = ''; env.effectiveUser = 'ich@example.org';
let page = c.doGet();
ok('verbunden: ohne erkannten Besitzer keine Seite', typeof page.getContent === 'function' && /Kartenscanner/.test(page.getContent()) && !page.template, page.getContent());
env.activeUser = 'fremd@example.org';
ok('verbunden: anderes Konto keine Seite', !c.doGet().template);
env.activeUser = 'ich@example.org';
page = c.doGet();
ok('verbunden: Besitzer (oder „Nutzer, der zugreift“) bekommt die Seite', page.template && page.template.mode === 'web', page.getContent && page.getContent().slice(0, 80));
const res2 = env.uiCall('scannerVerbinden', URL, true);
const key2 = res2.code.split('#k=')[1];
ok('neuer Code: alter gilt nicht mehr', res2.ok && key2 !== key && post(env, { code: key, aktion: 'hallo' }).ok === false &&
  post(env, { code: key2, aktion: 'hallo' }).ok === true);
const conn = JSON.parse(env.props.KARTENSCANNER);
env.props.KARTENSCANNER = J(Object.assign({}, conn, { ss: 'ANDERE' }));
ok('kopierte Tabelle: Verbindung gilt nicht, Web-App wieder ohne Schutz', post(env, { code: key2, aktion: 'hallo' }).ok === false &&
  (env.activeUser = '', c.doGet().template));
env.props.KARTENSCANNER = J(conn);
c.settingsSetMany_({ TAKEN_OVER_BY: 'https://docs.google.com/spreadsheets/d/NEU/edit', TAKEN_OVER_AT: '07.12.2026 10:00' });
ok('übernommene Tabelle: Hinweis auf die neue', /übernommen.*neuen Verbindungscode/.test(post(env, { code: key2, aktion: 'hallo' }).fehler));

t.done();

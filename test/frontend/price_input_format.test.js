// test/frontend/price_input_format.test.js
// Regresi parser level harga: koma vs titik, pemisah ribuan, dan pembulatan
// ke desimal instrumen. Parser ini dipakai bar alert TEK dan kolom Entry/SL/TP Sizing.
const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');

const html = fs.readFileSync(path.join(__dirname, '..', '..', 'index.html'), 'utf8');

function grab(startMarker, endMarker) {
  const start = html.indexOf(startMarker);
  assert.ok(start !== -1, `marker awal tidak ketemu: ${startMarker}`);
  const end = html.indexOf(endMarker, start);
  assert.ok(end !== -1, `marker akhir tidak ketemu: ${endMarker}`);
  return html.slice(start, end);
}

const src = grab('function tekAlertDecimals(', '\n// Harga acuan untuk peringatan');
const { parsePriceInput, tekAlertDecimals } = new Function(`${src}; return { parsePriceInput, tekAlertDecimals };`)();

const EUR = 'EURUSD';
const JPY = 'USDJPY';
const XAU = 'XAUUSD';

test('tekAlertDecimals: desimal per instrumen, termasuk format pair berslash', () => {
  assert.equal(tekAlertDecimals(EUR), 5);
  assert.equal(tekAlertDecimals('EUR/USD'), 5);
  assert.equal(tekAlertDecimals(JPY), 3);
  assert.equal(tekAlertDecimals(XAU), 2);
  assert.equal(tekAlertDecimals('XAU/USD'), 2);
});

test('pemisah tunggal (titik atau koma) selalu dibaca sebagai desimal', () => {
  assert.equal(parsePriceInput('1.09016', EUR).value, 1.09016);
  assert.equal(parsePriceInput('1,09016', EUR).value, 1.09016);
  assert.equal(parsePriceInput('1,09', EUR).value, 1.09);
  assert.equal(parsePriceInput('150,25', JPY).value, 150.25);
});

test('dua jenis pemisah: yang terakhir adalah desimal, sisanya ribuan', () => {
  assert.equal(parsePriceInput('1.090,16', EUR).value, 1090.16);
  assert.equal(parsePriceInput('1,090.16', EUR).value, 1090.16);
  assert.equal(parsePriceInput('1.090.160,25', EUR).value, 1090160.25);
});

test('spasi dan pemisah ribuan lain dibuang sebelum parsing', () => {
  assert.equal(parsePriceInput('1 090,16', EUR).value, 1090.16);
  assert.equal(parsePriceInput(' 1.09016 ', EUR).value, 1.09016);
  assert.equal(parsePriceInput('1\u00A0090,16', EUR).value, 1090.16);
  assert.equal(parsePriceInput("1'090.16", EUR).value, 1090.16);
});

test('pemisah berulang dengan grup 3 digit dibaca sebagai ribuan', () => {
  assert.equal(parsePriceInput('1.090.160', EUR).value, 1090160);
  assert.equal(parsePriceInput('1,800', XAU).value, 1.8);
});

test('masukan lebih presisi dari instrumen ditandai sudah dibulatkan', () => {
  const parsed = parsePriceInput('1.090166', EUR);
  assert.equal(parsed.ok, true);
  assert.equal(parsed.decimals, 5);
  assert.equal(parsed.value, 1.09017);
  assert.equal(parsed.rounded, true);
  assert.equal(parsed.entered, 1.090166);
  assert.equal(parsePriceInput('1,09016', EUR).rounded, false);
});

test('masukan tidak valid ditolak dengan pesan spesifik, bukan diam-diam jadi 0', () => {
  assert.equal(parsePriceInput('', EUR).ok, false);
  assert.match(parsePriceInput('', EUR).error, /belum diisi/);
  assert.equal(parsePriceInput('1,2,3', EUR).ok, false);
  assert.equal(parsePriceInput('1.2.3', EUR).ok, false);
  assert.equal(parsePriceInput('abc', EUR).ok, false);
  assert.equal(parsePriceInput('-1.09', EUR).ok, false);
  assert.match(parsePriceInput('-1.09', EUR).error, /positif/);
  assert.equal(parsePriceInput('0', EUR).ok, false);
  assert.equal(parsePriceInput('1e5', EUR).ok, false);
});

test('level ekstrem dari harga live wajib konfirmasi kedua, bukan langsung tersimpan', () => {
  assert.match(html, /const TEK_ALERT_WARN_PCT = 5;/);
  assert.match(html, /const TEK_ALERT_FAR_PCT = 20;/);
  const submit = grab('async function submitTekAlert(', '\nasync function deleteTekAlert');
  assert.match(submit, /devPct > TEK_ALERT_FAR_PCT/);
  assert.match(submit, /tekan tombol sekali lagi dalam 10 detik/);
  assert.match(submit, /tekAlertConfirm\.until/);
  const hint = grab('function updateTekAlertHint()', '\nfunction tekAlertDirLabel');
  assert.match(hint, /TEK_ALERT_WARN_PCT/);
  assert.match(hint, /kemungkinan salah pair atau salah ketik/);
});

test('form alert dan Sizing memakai parser yang sama', () => {
  assert.match(html, /id="tekAlertHint"/);
  assert.match(html, /id="tekAlertPrice"[^>]*oninput="updateTekAlertHint\(\)"/);
  const submit = grab('async function submitTekAlert(', '\nasync function deleteTekAlert');
  assert.match(submit, /parsePriceInput\(/);
  assert.doesNotMatch(submit, /replace\(',', '\.'\)/);
  const sizing = grab('function szAutoComputePips()', '\n\nfunction szUpdateRiskInfo');
  assert.match(sizing, /szReadPriceInput\('szEntryPrice'/);
  const form = grab('<!-- SIZING PANEL -->', '<!-- JURNAL PANEL -->');
  assert.match(form, /type="text" inputmode="decimal" id="szEntryPrice"/);
  assert.doesNotMatch(form, /type="number" id="szEntryPrice"/);
});

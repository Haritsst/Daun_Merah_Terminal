// test/vps/price_alerts_daemon.test.js — PLAN AJ: evaluasi harga live + format
// notifikasi Telegram alert harga, diuji sebagai fungsi murni tanpa network.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { createRequire } = require('node:module');
const { runInNewContext } = require('node:vm');

const daemon = require('../../vps/daemon.js');

const baseAlert = (over = {}) => ({
  id: 'pa_1', pair: 'EURUSD', target_price: 1.08500, direction: 'touch', note: '', ...over,
});

test('candle live memicu semua alert yang cocok dan Telegram harus menerima sebelum alert dihapus', async () => {
  const path = require.resolve('../../vps/daemon.js');
  const alerts = [
    baseAlert({ id: 'touch' }),
    baseAlert({ id: 'cross-1', direction: 'cross_up' }),
    baseAlert({ id: 'cross-2', direction: 'cross_up', target_price: 1.08505 }),
  ];
  const removed = [];
  let telegramCalls = 0;
  let now = Date.UTC(2026, 10, 24, 3);
  const context = {
    require: createRequire(path), module: { exports: {} }, console: { log() {}, warn() {} },
    process: { env: { TELEGRAM_BOT_TOKEN: 'test', TELEGRAM_CHAT_ID: 'test', UPSTASH_REDIS_REST_URL_2: 'https://redis.test' } },
    Date: class extends Date {
      constructor(...args) { super(...(args.length ? args : [now])); }
      static now() { return now; }
    },
    AbortSignal,
    fetch: async (url, { body }) => {
      if (url.startsWith('https://api.telegram.org/')) {
        telegramCalls++;
        return { ok: telegramCalls !== 1, status: telegramCalls === 1 ? 500 : 200, json: async () => ({ ok: true }) };
      }
      const command = JSON.parse(body);
      if (command[0] === 'EVAL') removed.push(command[5]);
      const result = command[0] === 'GET' ? JSON.stringify(alerts.filter(alert => !removed.includes(alert.id))) : 1;
      return { ok: true, json: async () => ({ result }) };
    },
  };
  runInNewContext(readFileSync(path, 'utf8'), context, { filename: path });
  await runInNewContext('fetchPriceAlerts(true)', context);
  const message = price => ({
    msg_type: 'ohlc',
    ohlc: { symbol: 'frxEURUSD', open_time: 1795489200, open: price, high: price, low: price, close: price },
  });
  context.message = message('1.0849');
  await runInNewContext('handleOhlcvUpdate(derivCandleFromMessage(message))', context);
  assert.equal(telegramCalls, 1, 'sentuh boleh terpicu pada sampel pertama');
  assert.deepEqual(removed, [], 'Telegram menolak pesan, alert harus tetap ada');
  context.message = message('1.0851');
  await runInNewContext('handleOhlcvUpdate(derivCandleFromMessage(message))', context);
  await new Promise(setImmediate);
  assert.deepEqual(removed.sort(), ['cross-1', 'cross-2']);
  now += 61000;
  await runInNewContext("deliverPriceAlert(pendingPriceAlerts.get('touch'))", context);
  assert.deepEqual(removed.sort(), ['cross-1', 'cross-2', 'touch']);
  assert.equal(telegramCalls, 4);
});

// ── evaluatePriceAlert ───────────────────────────────────────────────────────

test('evaluatePriceAlert: touch bernilai benar saat harga menyentuh level', () => {
  assert.equal(daemon.evaluatePriceAlert(baseAlert(), 1.08500, 1.08480), true);
  // toleransi 1 pip: 1.08509 masih dihitung menyentuh
  assert.equal(daemon.evaluatePriceAlert(baseAlert(), 1.08509, 1.08480), true);
  // 5 pip jauh = belum
  assert.equal(daemon.evaluatePriceAlert(baseAlert(), 1.08450, 1.08440), false);
});

test('evaluatePriceAlert: touch ikut terpicu saat tick MELGOMPATI level (gap)', () => {
  assert.equal(daemon.evaluatePriceAlert(baseAlert(), 1.08520, 1.08480), true);
  assert.equal(daemon.evaluatePriceAlert(baseAlert(), 1.08470, 1.08510), true);
});

test('evaluatePriceAlert: cross_up butuh perpindahan sisi, bukan kesamaan persis', () => {
  const alert = baseAlert({ direction: 'cross_up' });
  assert.equal(daemon.evaluatePriceAlert(alert, 1.08520, 1.08480), true, 'gap melewati target tetap terdeteksi');
  assert.equal(daemon.evaluatePriceAlert(alert, 1.08520, 1.08510), false, 'sudah di atas sejak tick sebelumnya bukan tembus baru');
  assert.equal(daemon.evaluatePriceAlert(alert, 1.08490, 1.08480), false);
  assert.equal(daemon.evaluatePriceAlert(alert, 1.08500, 1.08499), true, 'tepat di level dihitung tembus');
});

test('evaluatePriceAlert: cross_down cermin dari cross_up', () => {
  const alert = baseAlert({ direction: 'cross_down' });
  assert.equal(daemon.evaluatePriceAlert(alert, 1.08470, 1.08520), true);
  assert.equal(daemon.evaluatePriceAlert(alert, 1.08470, 1.08480), false, 'sudah di bawah sejak awal bukan tembus baru');
});

test('evaluatePriceAlert: sampel pertama (prev null) tidak pernah memicu', () => {
  assert.equal(daemon.evaluatePriceAlert(baseAlert({ direction: 'cross_up' }), 1.08600, null), false);
  assert.equal(daemon.evaluatePriceAlert(baseAlert(), 1.08500, null), true, 'touch boleh dari sampel pertama');
});

test('evaluatePriceAlert: input rusak gagal-tertutup', () => {
  assert.equal(daemon.evaluatePriceAlert(null, 1.085, 1.084), false);
  assert.equal(daemon.evaluatePriceAlert(baseAlert({ target_price: 'x' }), 1.085, 1.084), false);
  assert.equal(daemon.evaluatePriceAlert(baseAlert(), NaN, 1.084), false);
  assert.equal(daemon.evaluatePriceAlert(baseAlert({ target_price: 0 }), 1.085, 1.084), false);
});

test('alertPipSize: JPY 0.01, XAU 0.1, FX mayor 0.0001', () => {
  assert.equal(daemon.alertPipSize('USDJPY'), 0.01);
  assert.equal(daemon.alertPipSize('XAUUSD'), 0.1);
  assert.equal(daemon.alertPipSize('EURUSD'), 0.0001);
});

// ── Format notifikasi Telegram ───────────────────────────────────────────────

test('formatPriceAlertTelegram: format lengkap, tanpa emoji, waktu WIB benar', () => {
  const nowMs = Date.UTC(2026, 10, 20, 13, 5); // 20:05 WIB
  const text = daemon.formatPriceAlertTelegram(
    baseAlert({ note: 'Retest S/R' }),
    { currentPrice: 1.08501, previousPrice: 1.08480, nowMs }
  );
  const lines = text.split('\n');
  assert.equal(lines[0], '*[ALERT HARGA - DAUN MERAH]*');
  assert.equal(lines[1], 'Pair: EUR/USD');
  assert.equal(lines[2], 'Status: Harga menyentuh level alert');
  assert.equal(lines[3], 'Level Target: 1.08500');
  assert.equal(lines[4], 'Harga Pasar: 1.08501 (dari bawah)');
  assert.equal(lines[5], 'Waktu: 20:05 WIB');
  assert.equal(lines[6], 'Catatan: Retest S/R');
  // ATURAN.md §4.1 — tidak boleh ada emoji / karakter non-ASCII di pesan UI.
  assert.equal(/[^\x00-\x7F]/.test(text), false, 'pesan Telegram wajib ASCII murni (tanpa emoji)');
});

test('formatPriceAlertTelegram: status cross + label XAU + catatan kosong', () => {
  const nowMs = Date.UTC(2026, 10, 20, 0, 0); // 07:00 WIB
  const text = daemon.formatPriceAlertTelegram(
    { id: 'pa_2', pair: 'XAUUSD', target_price: 2650.5, direction: 'cross_down', note: '' },
    { currentPrice: 2650.1, previousPrice: 2650.9, nowMs }
  );
  assert.match(text, /Pair: XAU\/USD/);
  assert.match(text, /Status: Harga menembus turun level alert/);
  assert.match(text, /Level Target: 2650\.50/);
  assert.match(text, /Harga Pasar: 2650\.10 \(dari atas\)/);
  assert.match(text, /Waktu: 07:00 WIB/);
  assert.match(text, /Catatan: Tidak ada catatan/);
  assert.equal(/[^\x00-\x7F]/.test(text), false);
});

test('formatPriceAlertTelegram: desimal JPY 3 digit', () => {
  const text = daemon.formatPriceAlertTelegram(
    { id: 'pa_3', pair: 'USDJPY', target_price: 154.25, direction: 'touch', note: '' },
    { currentPrice: 154.249, previousPrice: 154.26, nowMs: Date.UTC(2026, 10, 20, 2, 0) }
  );
  assert.match(text, /Level Target: 154\.250/);
  assert.match(text, /Harga Pasar: 154\.249/);
});

// ── Sumber harga: langsung vs silang ─────────────────────────────────────────

test('alertPairPrice: pakai harga langsung bila pair tersedia dan segar', () => {
  const now = 1_000_000;
  const rates = { EURUSD: 1.085 };
  const at = { EURUSD: now - 1000 };
  assert.equal(daemon.alertPairPrice('EURUSD', rates, at, now), 1.085);
});

test('alertPairPrice: NZDCAD dihitung silang NZDUSD x USDCAD', () => {
  const now = 1_000_000;
  const rates = { NZDUSD: 0.6, USDCAD: 1.4 };
  const at = { NZDUSD: now - 1000, USDCAD: now - 1000 };
  // 1 NZD = 0.6 USD, 1 USD = 1.4 CAD -> 1 NZD = 0.84 CAD
  assert.equal(daemon.alertPairPrice('NZDCAD', rates, at, now), 0.6 * 1.4);
});

test('alertPairPrice: CADCHF dihitung dari USDCAD dan USDCHF (keduanya terbalik)', () => {
  const now = 1_000_000;
  const rates = { USDCAD: 1.4, USDCHF: 0.88 };
  const at = { USDCAD: now - 1000, USDCHF: now - 1000 };
  // 1 CAD = (1/1.4) USD, 1 USD = 0.88 CHF -> selisih floating point wajar
  const expected = (1 / 1.4) * 0.88;
  assert.ok(Math.abs(daemon.alertPairPrice('CADCHF', rates, at, now) - expected) < 1e-12);
});

test('alertPairPrice: harga basi (> 3 menit) tidak dipakai — lebih baik tunggu daripada kirim level salah', () => {
  const now = 10_000_000;
  const rates = { NZDUSD: 0.6, USDCAD: 1.4 };
  const at = { NZDUSD: now - 10 * 60 * 1000, USDCAD: now - 10 * 60 * 1000 };
  assert.equal(daemon.alertPairPrice('NZDCAD', rates, at, now), null);
  assert.equal(daemon.alertPairPrice('EURUSD', { EURUSD: 1.1 }, { EURUSD: now - 10 * 60 * 1000 }, now), null);
});

// ── Rencana langganan tick ───────────────────────────────────────────────────

test('planAlertSymbols: pair tanpa simbol Deriv langsung memakai leg USD (tanpa langganan baru)', () => {
  const symbols = daemon.planAlertSymbols([{ pair: 'NZDCAD', target_price: 0.79 }]);
  // NZDUSD & USDCAD sudah dialirkan candle Q-3, jadi tidak perlu langganan tick.
  assert.deepEqual([...symbols], []);
});

test('planAlertSymbols: pair yang punya simbol Deriv tapi tidak dialirkan candle ikut dilanggan', () => {
  assert.deepEqual([...daemon.planAlertSymbols([{ pair: 'EURCAD', target_price: 1.57 }])], ['frxEURCAD']);
  assert.deepEqual([...daemon.planAlertSymbols([{ pair: 'XAUUSD', target_price: 2650 }])], ['frxXAUUSD']);
});

test('planAlertSymbols: pair yang sudah dialirkan candle tidak menambah langganan', () => {
  assert.deepEqual([...daemon.planAlertSymbols([{ pair: 'EURUSD', target_price: 1.1 }, { pair: 'GBPJPY', target_price: 200 }])], []);
});

test('planAlertSymbols: daftar alert kosong = tidak ada langganan', () => {
  assert.deepEqual([...daemon.planAlertSymbols([])], []);
});

// ── Irama refresh: 30 detik, berhenti total saat pasar tutup ────────────────

test('refreshPriceAlertsTick: 30 detik, nol command Redis saat pasar tutup', async () => {
  const path = require.resolve('../../vps/daemon.js');
  // 2026-11-28 = Sabtu (pasar tutup penuh), 2026-11-27 03:00 UTC = Jumat (buka).
  let now = Date.UTC(2026, 10, 28, 12);
  const commands = [];
  const context = {
    require: createRequire(path), module: { exports: {} }, console: { log() {}, warn() {} },
    process: { env: { UPSTASH_REDIS_REST_URL_2: 'https://redis.test', REDIS_ACTIVE_ACCOUNT: '2' } },
    Date: class extends Date {
      constructor(...args) { super(...(args.length ? args : [now])); }
      static now() { return now; }
    },
    AbortSignal,
    fetch: async (url, { body }) => {
      commands.push(JSON.parse(body)[0]);
      return { ok: true, json: async () => ({ result: '[]' }) };
    },
  };
  runInNewContext(readFileSync(path, 'utf8'), context, { filename: path });
  assert.equal(runInNewContext('PRICE_ALERTS_REFRESH_MS', context), 30000, 'refresh alert harga = 30 detik');

  await runInNewContext('refreshPriceAlertsTick()', context);
  assert.deepEqual(commands, [], 'sabtu: tidak ada GET Redis sama sekali');

  now = Date.UTC(2026, 10, 27, 3);
  await runInNewContext('refreshPriceAlertsTick()', context);
  assert.deepEqual(commands, ['GET'], 'pasar buka: satu GET untuk menyegarkan daftar');
});

test('refreshPriceAlertsTick: alert yang dibatalkan user tidak dikirim ulang dari state lama', async () => {
  const path = require.resolve('../../vps/daemon.js');
  let now = Date.UTC(2026, 10, 28, 12); // Sabtu — pasar tutup
  const commands = [];
  let telegramCalls = 0;
  const context = {
    require: createRequire(path), module: { exports: {} }, console: { log() {}, warn() {} },
    process: { env: { UPSTASH_REDIS_REST_URL_2: 'https://redis.test', REDIS_ACTIVE_ACCOUNT: '2', TELEGRAM_BOT_TOKEN: 't', TELEGRAM_CHAT_ID: 'c' } },
    Date: class extends Date {
      constructor(...args) { super(...(args.length ? args : [now])); }
      static now() { return now; }
    },
    AbortSignal,
    fetch: async (url, { body }) => {
      if (String(url).startsWith('https://api.telegram.org/')) {
        telegramCalls++;
        return { ok: true, status: 200, json: async () => ({ ok: true }) };
      }
      commands.push(JSON.parse(body)[0]);
      return { ok: true, json: async () => ({ result: '[]' }) }; // daftar alert KOSONG = alert sudah dibatalkan
    },
  };
  runInNewContext(readFileSync(path, 'utf8'), context, { filename: path });
  // Pengiriman tertunda dari alert yang SUDAH dibatalkan user (tidak ada lagi di Redis).
  runInNewContext(`pendingPriceAlerts.set('pa_batal', {
    alert: { id: 'pa_batal', pair: 'EURUSD', target_price: 1.085, direction: 'touch', note: '' },
    price: 1.085, prev: 1.0848, triggeredAt: Date.now(), retryAt: 0, sent: false, busy: false,
  })`, context);

  await runInNewContext('refreshPriceAlertsTick()', context);
  assert.equal(telegramCalls, 0, 'sabtu: retry Telegram ditahan, alert batal tidak terkirim');
  assert.deepEqual(commands, [], 'sabtu: tidak ada pembacaan Redis sama sekali');

  now = Date.UTC(2026, 10, 30, 3); // Senin — pasar buka
  await runInNewContext('refreshPriceAlertsTick()', context);
  assert.deepEqual(commands, ['GET'], 'pembacaan pertama saat buka menyaring lebih dulu');
  assert.equal(telegramCalls, 0, 'alert batal tersaring sebelum retry dijalankan');
  assert.equal(runInNewContext('pendingPriceAlerts.size', context), 0, 'pengiriman tertunda dibuang');
});

test('ALERT_DERIV_SYMBOLS: 4 pair yang tidak tersedia di feed Deriv TIDAK didaftarkan', () => {
  // Dokumentasi hidup: kalau Deriv menambah simbol ini, test ini yang mengingatkan
  // untuk memindahkannya dari jalur silang ke jalur langsung.
  for (const pair of ['NZDCAD', 'NZDCHF', 'CADCHF', 'CADJPY']) {
    assert.equal(daemon.ALERT_DERIV_SYMBOLS.includes('frx' + pair), false);
  }
  assert.equal(daemon.ALERT_DERIV_SYMBOLS.includes('frxXAUUSD'), true);
});

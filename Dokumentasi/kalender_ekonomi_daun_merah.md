# Kalender Ekonomi Daun Merah — Riset Driver vs Quiet Anchor & Jadwal Minggu Tenang

```
=== ATURAN FILE INI (WAJIB PATUH — SOT: ATURAN.md di root) ===
TUJUAN   : Mencatat hasil backtest Driver vs Quiet Anchor serta daftar tanggal kalender ekonomi mingguan ke depan yang bebas High-Impact (maksimal Medium Impact) untuk 8 mata uang utama.
BOLEH    : Data jadwal kalender ke depan bertanggal & sumber jelas, hasil backtest terukur beserta batas statistiknya, aturan seleksi Anchor vs Driver.
DILARANG : Changelog teknis kode (-> daun_merah.md), konfigurasi produksi AI/vendor (-> daun_merah_ai.md / daun_merah_vendor.md), klaim edge pasti jika p-value belum signifikan.
FORMAT   : Perbarui jadwal mingguan ke depan per blok tanggal (semua jam dalam WIB / UTC+7); ringkasan temuan riset ditautkan ke daun_merah_riset.md.
Entri yang melanggar = salah tempat, wajib dipindah.
```

> **Ringkasan tujuan strategi:** Jangan memaksakan kedua mata uang dalam satu pair sama-sama sepi kalender (terlalu jarang dan sering terseret limpahan USD/global). Fokus pada **Driver vs Quiet Anchor**: pasangkan satu mata uang yang sedang punya kejutan penggerak kuat (**Driver**) dengan satu mata uang yang minggunya bersih dari *High Impact* (**Quiet Anchor**) sebagai lawan yang lebih kecil risiko kejutan domestiknya.

---

## 1. Hasil Backtest: Driver USD vs Quiet Anchor (Jan 2024 – Mar 2025)

Hasil uji awal ini disimpan sebagai riwayat. Untuk penilaian strategi setelah pembatasan satu posisi per rilis, gunakan [uji H1 2020–2026](#uji-lanjutan-h1-20202026).

**Sumber data & metodologi:**
- **Kalender:** 6.195 baris historis Forex Factory (`2024-01-01` s/d `2025-04-07`) dengan label asli *High / Medium / Low Impact*, nilai `Actual` dan `Forecast`.
- **Harga:** OHLC harian Yahoo Finance (`1d`) untuk 7 pair utama USD (`EURUSD`, `GBPUSD`, `AUDUSD`, `NZDUSD`, `USDCAD`, `USDCHF`, `USDJPY`).
- **Pemicu Driver:** kejutan jelas data *High-Impact* USD (`Core CPI m/m` / `CPI m/m` beda >= 0,05%, `Non-Farm Employment Change` beda >= 25K, `ISM Manufacturing/Services PMI` beda >= 1,0 poin, `Retail Sales m/m` beda >= 0,2%). Hari dengan dua sinyal berlawanan arah dikeluarkan (46 hari kejutan bersih dari 47 hari).
- **Aturan eksekusi seragam (tanpa *cherry-picking* chart & tanpa *look-ahead*):**
  - Entry pada **Close hari rilis (`D0 Close`)** searah kejutan USD.
  - **SL = `1,0x ATR(14)`**, **TP = `1,5x ATR(14)`**, keluar paksa maksimal hari ke-5 (`D+5 Close`) jika belum kena SL/TP.
  - Biaya transaksi **1,5 pip** dipotong di setiap trade.
- **Definisi kelompok pembanding:**
  - **Keranjang A — Anchor Tenang:** mata uang lawan memiliki **0 event High-Impact** pada jendela `D0` s/d `D0+5` hari kalender.
  - **Keranjang B — Lawan Sibuk:** mata uang lawan memiliki **>= 1 event High-Impact** pada jendela `D0` s/d `D0+5` hari kalender.

### Tabel Hasil Perbandingan

| Skenario Uji | Keranjang A: Anchor Tenang | Keranjang B: Lawan Sibuk | Catatan |
|---|---|---|---|
| **Semua kejutan USD** (CPI, NFP, ISM, Retail) | N=159 \| Win **50,9%** \| Total **+21,04R** (+0,132R/trade) \| MaxDD 20,53R | N=128 \| Win 46,9% \| Total +1,79R (+0,014R/trade) \| MaxDD 22,96R | Anchor Tenang unggul +19,25R |
| **Khusus CPI & NFP saja** (Driver Tier-1) | N=71 \| Win **62,0%** \| Total **+31,42R** (+0,442R/trade) \| MaxDD **6,02R** | N=41 \| Win 61,0% \| Total +11,35R (+0,277R/trade) \| MaxDD 8,22R | ISM & Retail justru menyumbang rugi di kedua kelompok |
| **Portfolio 1R/hari kejadian** (risiko dibagi rata per hari) | N=41 hari \| Win **56,1%** \| Total **+3,34R** (+0,081R/event) \| MaxDD **5,66R** | N=41 hari \| Win 43,9% \| Total +1,26R (+0,031R/event) \| MaxDD 7,05R | Selisih +0,051R/event, **one-sided p = 0,3281** |

### Breakdown per Mata Uang Anchor Tenang (Semua Kejutan USD)

| Anchor | N | Win Rate | Total R | Avg R/trade | Avg 3D Net (pip) |
|---|---:|---:|---:|---:|---:|
| **JPY** | 40 | 55,0% | +6,09R | +0,152R | +6,5 |
| **AUD** | 17 | 58,8% | +4,95R | +0,291R | +1,4 |
| **CHF** | 29 | 51,7% | +4,51R | +0,156R | -4,7 |
| **GBP** | 15 | 53,3% | +2,06R | +0,137R | +14,0 |
| **EUR** | 30 | 43,3% | +1,15R | +0,038R | +0,5 |
| **CAD** | 12 | 50,0% | +0,77R | +0,064R | +12,6 |
| **NZD** | 30 | 40,0% | -1,85R | -0,062R | -6,4 |

### Batas & Kesimpulan Uji Backtest
1. **Arah hasil mendukung konsep:** dengan aturan entry/exit yang identik, memilih **Anchor Tenang** secara konsisten mengungguli **Lawan Sibuk** (win rate lebih tinggi, total R lebih besar, drawdown lebih rendah), dan efeknya paling kuat saat Driver dibatasi hanya pada **US CPI & US NFP** (Win Rate 62,0%, +31,42R, MaxDD 6,02R).
2. **Belum signifikan secara statistik pada level event-portfolio (`p = 0,3281`, N=41 hari):** karena banyak pair USD bergerak searah pada hari yang sama, uji per hari kejadian menunjukkan keunggulan +0,051R/event belum lolos ambang statistik konvensional. Perlu sampel lebih panjang (2022–2023 & 2025–2026) serta integrasi filter konfirmasi teknikal/risk-regime sebelum dijadikan aturan otomatis.
3. **Catatan safe-haven:** dalam uji dengan filter mengecualikan short JPY/CHF saat kejutan USD bearish (`N=144`), performa rata-rata per trade naik tipis dari `+0,102R` menjadi `+0,108R`.

### Uji lanjutan H1 2020–2026

**1 Desember 2026.** Dalam periode uji terpisah (April 2025–13 November 2026), strategi yang hanya memilih lawan tenang menghasilkan **−1,53R dalam 24 posisi**. Pada 23 tanggal yang bisa dibandingkan langsung, lawan tenang menghasilkan **−0,55R**, sementara lawan sibuk **+5,37R**. Selisih sebesar **−0,257R per rilis** memiliki interval bootstrap 95% **[−0,752R, +0,296R]**. Data belum menunjukkan bahwa filter kalender memberi keunggulan atau bahwa strategi lawan tenang menghasilkan profit secara konsisten. `1R` adalah jarak risiko awal per posisi sebelum biaya.

#### Hasil utama

| Periode | Rilis yang bisa dibandingkan | Tenang, total / rata-rata | Sibuk, total / rata-rata | Tenang sebagai strategi mandiri |
|---|---:|---:|---:|---:|
| 2020–2023, sampel retrospektif tambahan | 54 | +4,99R / +0,092R | +1,34R / +0,025R | +4,40R, 57 posisi |
| Jan 2024–Mar 2025, cakupan uji awal | 16 | −2,81R / −0,175R | −3,91R / −0,244R | −4,85R, 18 posisi |
| **Apr 2025–13 Nov 2026, periode uji terpisah** | **23** | **−0,55R / −0,024R** | **+5,37R / +0,233R** | **−1,53R, 24 posisi** |
| Jan 2020–13 Nov 2026, keseluruhan | 93 | +1,63R / +0,018R | +2,81R / +0,030R | −1,99R, 99 posisi |

Pada periode uji terpisah, 43,5% posisi lawan tenang berakhir untung dan penurunan terbesar dari puncak hasilnya 5,47R. Lawan sibuk mencatat 56,5% dan 3,81R. Stop-loss tersentuh pada 12 dari 23 posisi lawan tenang dan 8 dari 23 posisi lawan sibuk. Untuk strategi tenang mandiri, rata-ratanya −0,064R per posisi dengan interval 95% [−0,495R, +0,417R] dan penurunan terbesar 6,45R. Uji satu sisi untuk keunggulan tenang atas sibuk menghasilkan `p = 0,840` pada periode terpisah dan `p = 0,541` untuk keseluruhan. Interval dihasilkan dari 10.000 pengambilan ulang blok kalender 28 hari pada selisih kedua posisi di rilis yang sama.

| Pemeriksaan periode uji terpisah | Rilis | Tenang | Sibuk | Tenang mandiri |
|---|---:|---:|---:|---:|
| CPI saja | 10 | +3,49R | +3,65R | +2,51R |
| NFP saja | 13 | −4,04R | +1,72R | −4,04R |
| Spread 2×, slippage 0,5 pip dan tambahan biaya pendanaan 2 poin persentase per tahun | 23 | −0,97R | +2,87R | −1,96R |
| Entry pada pembukaan H1 pertama setelah rilis, sekitar 30 menit | 22 | +0,41R | +13,61R | +1,27R |
| Kalender hanya selama minggu rilis, posisi tetap boleh menginap sampai D+5 | 26 | +1,40R | +5,65R | −0,21R |

Rincian CPI dan NFP memakai posisi yang lolos aturan portofolio gabungan, sehingga jumlah rilisnya kecil dan angka tersebut bersifat eksploratif. Uji tambahan pada Januari 2020–Februari 2022 dengan bid dan ask asli Dukascopy menghasilkan −4,85R untuk lawan tenang dan −1,43R untuk lawan sibuk pada masing-masing 32 posisi. HistData dengan spread perkiraan pada rentang yang sama menghasilkan −3,61R dan −3,03R pada masing-masing 31 posisi. Kedua sumber memberi arah hasil yang sama pada rentang itu, dengan perbedaan pemilihan pair dan besar hasil.

#### Data, aturan, dan batas interpretasi

- **Kalender dan sinyal.** Arsip Hanover memuat 31.155 agenda untuk delapan mata uang pada rentang uji. Dari 157 tanggal CPI atau NFP berlabel High yang tercatat, 28 berada di bawah ambang kejutan dan satu rilis (10 November 2026) memiliki jendela lima sesi yang melampaui batas harga. Arah USD mengikuti selisih actual terhadap forecast minimal 0,05 poin persentase untuk CPI m/m atau core CPI m/m berlabel High dan 25 ribu untuk NFP. Bila dua sinyal dalam rilis berbeda arah, tanggal dilewati. Seluruh 33 baris CPI/NFP pada sampel 2026 cocok dengan arsip kedua, termasuk jam UTC, actual, dan forecast. Rilis CPI bulanan yang terdampak penutupan pemerintah AS 2025 mengikuti ketersediaan seri aslinya. [Arsip Hanover](https://www.forexfactory.com/thread/post/8386334) · [CSV UTC yang digunakan](https://drive.google.com/file/d/1Nm74wfM3fs0lV4rko4NqiraBFXHOnH8z/view) · [Arsip pembanding 2026](https://github.com/janickfarrell/forfac) · [Jadwal BLS setelah penutupan pemerintah](https://www.bls.gov/bls/2025-lapse-revised-release-dates.htm)
- **Definisi tenang dan pemilihan posisi.** Status tenang berarti nol High sejak Minggu pukul 17.00 New York sampai akhir minggu rilis dan seluruh jendela posisi yang direncanakan. Dampak Medium masih diperbolehkan. Lawan dengan setidaknya satu High menjadi pembanding. Dalam tiap kelompok, pilih satu pair dengan spread terkecil relatif terhadap ATR berdasarkan 24 batang H1 sebelum entry. Dari 128 rilis dengan horizon lengkap, 116 punya kedua kelompok dan 12 tidak punya lawan tenang yang memenuhi syarat. Sebanyak 23 dari 116 rilis dilewati di pembandingan berpasangan karena posisi sebelumnya masih terbuka di salah satu kelompok. Strategi mandiri hanya memperhitungkan posisi tenangnya sendiri.
- **Harga dan eksekusi.** Bid M1 HistData untuk tujuh pair USD diagregasi ke H1 dari waktu sumber UTC−5 tetap. Desember 2019 dari Dukascopy digunakan untuk pemanasan ATR dan untuk menaksir ask dari median spread per pair dan jam New York sebelum periode uji. Arsip HistData yang tersedia berakhir pada 13 November 2026 untuk ketujuh pair. Entry H1 pukul 10.00 New York (sekitar 90 menit setelah rilis), SL 1× ATR(14) harian yang sudah selesai, TP 1,5× ATR, dan batas keluar D+5 sesi pada penutupan New York. Jika satu H1 menyentuh kedua batas, SL didahulukan. Stop yang dilompati gap memakai harga pembukaan yang lebih buruk. Jika harga penutupan terjadwal kosong, eksekusi menggunakan pembukaan H1 berikutnya di pair yang sama. Kasus ini terjadi sekali pada NZD/USD dalam simulasi utama, dari rilis 12 April 2023. [Spesifikasi HistData](https://www.histdata.com/f-a-q/data-files-detailed-specification/) · [Harga historis bid/ask Dukascopy](https://www.dukascopy.com/api/data/get/historical-data-export)
- **Biaya.** Hasil memakai estimasi spread, komisi pulang-pergi 0,70 pip, slippage 0,25 pip pada entry dan exit pasar/stop, serta biaya atau kredit inap per hari berdasarkan selisih suku bunga kebijakan harian BIS dan tambahan 1 poin persentase per tahun. Model mengenakan tiga hari biaya pada Rabu, atau Kamis untuk USD/CAD. Swap aktual broker serta penyesuaian libur settlement belum tersedia dalam simulasi. [Suku bunga harian BIS](https://data.bis.org/topics/CBPOL) · [Ketentuan rollover Dukascopy](https://wiki.dukascopy.com/en/forex-cfds/account-management/rollovers)
- **Kekuatan bukti.** Tanggal pengujian terpisah dimulai setelah periode uji awal. Tidak ada pencarian parameter optimal pada periode itu. Kalender historis bisa memuat jadwal dan label yang diperbarui setelah kejadian. Pemilihan pair menghasilkan konsentrasi USD/JPY (60 dari 93 posisi tenang pada pembandingan keseluruhan), sehingga hasil mengukur aturan pemilihan tersebut dan masih bisa dipengaruhi oleh karakter tiap mata uang.

#### Reproduksi

Simpan CSV UTC Hanover dan [CSV harian BIS](https://stats.bis.org/api/v1/data/WS_CBPOL/D.US+XM+GB+JP+CH+CA+AU+NZ?startPeriod=2019-12-01&endPeriod=2026-11-27&format=csv) ke direktori cache. SHA-256 CSV kalender yang dipakai adalah `b3c8436a2417c69ef3474517b93456a7a0209aa8afbc229207ed50db45f059fa`. Script menghasilkan `report.json` dan `release-audit.csv` dengan setiap rilis, pair terpilih, sebab keluar, biaya, dan hasil.

```powershell
python scripts/download_quiet_anchor_histdata.py .cache/quiet-anchor/histdata
python scripts/download_quiet_anchor_prices.py .cache/quiet-anchor/prices --through-month 2019-12-01
python -X utf8 scripts/backtest_quiet_anchor.py .cache/quiet-anchor/ff-hanover.csv .cache/quiet-anchor/histdata .cache/quiet-anchor/prices .cache/quiet-anchor/bis-rates.csv --out .cache/quiet-anchor/final
```

Untuk memeriksa silang sumber harga, unduh Dukascopy hingga Februari 2022 lalu tambahkan `--verify-dukascopy-through 2022-02-28`. Python memerlukan zona waktu IANA `America/New_York`. Arsip harga dan kalender mentah tinggal di cache lokal.

---

## 2. Kalender Ekonomi Ke Depan: Minggu Tenang (Bebas High-Impact)

**Diperbarui:** 1 Desember 2026 (seluruh waktu dalam **WIB / UTC+7**).
**Sumber:** TradingView Economic Calendar (`economic-calendar.tradingview.com/events`) dikalibrasi ke standar *High-Impact* Forex Factory + jadwal resmi BLS (AS) & rapat bank sentral (Fed, ECB, BoE, BoJ, SNB, RBA, RBNZ, BoC).
**Batas cakupan:** Jadwal rilis ekonomi detail baru dipublikasikan kalender sekitar 4–6 minggu ke depan (Desember 2026 lengkap). Untuk Januari–Februari 2027, baru jadwal rapat suku bunga bank sentral yang sudah terkunci; data bulanan rutin (CPI, NFP, GDP, ketenagakerjaan) wajib dicek ulang mendekati pergantian bulan.

### Desember 2026 — Peta Mingguan Lengkap

#### Minggu 1: Senin, 30 Nov – Jumat, 4 Des 2026 *(Minggu Berjalan)*
- **Mata Uang TENANG (0 High-Impact / maks Medium):**
  - **GBP** *(10 Med, 6 Low — BoE Consumer Credit, Mortgage Approvals, Money Supply M4)*
  - **JPY** *(5 Med, 9 Low — Unemployment Rate Sel 06:30 WIB, Capital Spending, Housing Starts)*
  - **NZD** *(3 Med, 10 Low — ANZ Business Confidence, Money Supply M3, Budget Balance)*
- **Mata Uang SIBUK / DRIVER (Ada High-Impact):**
  - **USD:** ISM Manufacturing PMI (Sel 1 Des 22:00 WIB), JOLTs (Sel 22:00 WIB), ADP Employment (Rab 2 Des 20:15 WIB), ISM Services PMI (Kam 3 Des 22:00 WIB), **Non-Farm Payrolls & Unemployment Rate (Jum 4 Des 20:30 WIB)**.
  - **EUR:** CPI Flash Eurozone (Sel 1 Des 17:00 WIB) & CPI negara bagian Jerman.
  - **AUD:** GDP QoQ/YoY (Rab 2 Des 07:30 WIB).
  - **CHF:** CPI / Inflation Rate MoM/YoY (Rab 2 Des 14:30 WIB).
  - **CAD:** GDP QoQ (Sen 30 Nov 20:30 WIB) & Employment Change / Unemployment Rate (Jum 4 Des 20:30 WIB).
- **Pasangan Driver-vs-Anchor:** Driver **USD / EUR / AUD / CAD** melawan Anchor **GBP / JPY / NZD**.

#### Minggu 2: Senin, 7 Des – Jumat, 11 Des 2026 *(Minggu 5 Bank Sentral + US CPI)*
- **Mata Uang TENANG (0 High-Impact / maks Medium):**
  - **EUR** *(12 Med, 12 Low — Factory Orders Jerman, Sentix Investor Confidence, GDP QoQ 3rd Est)*
  - **JPY** *(17 Med, 14 Low — Household Spending, Reuters Tankan, Leading Index)*
- **Mata Uang SIBUK / DRIVER (Ada High-Impact):**
  - **AUD:** RBA Interest Rate Decision (Sel 8 Des 10:30 WIB).
  - **NZD:** RBNZ Interest Rate Decision & MPS (Rab 9 Des 08:00 WIB).
  - **CAD:** BoC Interest Rate Decision (Rab 9 Des 21:45 WIB).
  - **USD:** **FOMC Rate Decision & SEP/Dot Plot** (Kam 10 Des 02:00 WIB) + **US CPI / Core CPI** (Kam 10 Des 20:30 WIB).
  - **CHF:** SNB Interest Rate Decision & Assessment (Kam 10 Des 15:30 WIB).
  - **GBP:** UK GDP MoM (Jum 11 Des 14:00 WIB).
- **Pasangan Driver-vs-Anchor:** Hanya **EUR** dan **JPY** yang bersih High-Impact minggu ini (contoh: `EUR/USD`, `USD/JPY`, `EUR/AUD`, `AUD/JPY` — tetap cek arah *risk-on/risk-off* untuk JPY).

#### Minggu 3: Senin, 14 Des – Jumat, 18 Des 2026 *(Minggu ECB, BoE, BoJ)*
- **Mata Uang TENANG (0 High-Impact / maks Medium):**
  - **CHF** *(1 Med [Balance of Trade Kam 17 Des 14:00 WIB], 2 Low — satu-satunya mata uang tenang minggu ini)*
- **Mata Uang SIBUK / DRIVER (Ada High-Impact):**
  - **CAD:** CPI Kanada (Sen 14 Des 20:30 WIB).
  - **USD:** PPI (Sel 15 Des), Retail Sales (Rab 16 Des 20:30 WIB), Initial Jobless Claims.
  - **GBP:** Claimant Count/Unemployment (Sel 15 Des 14:00 WIB), UK CPI (Rab 16 Des 14:00 WIB), Flash PMI (Rab 16:30 WIB), **BoE Rate Decision** (Kam 17 Des 19:00 WIB), Retail Sales (Jum 18 Des 14:00 WIB).
  - **EUR:** Flash PMI DE/FR/EU (Rab 16 Des), **ECB Rate Decision & Press Conf** (Kam 17 Des 20:15 WIB).
  - **NZD:** GDP QoQ/YoY (Kam 17 Des 04:45 WIB).
  - **AUD:** Employment Change & Unemployment Rate (Kam 17 Des 07:30 WIB).
  - **JPY:** Tankan Large Mfg (Sen 14 Des 06:50 WIB) & **BoJ Policy Decision** (Jum 18 Des 09:30 WIB).
- **Pasangan Driver-vs-Anchor:** Hanya **CHF** yang bebas High-Impact (`USD/CHF`, `EUR/CHF`, `GBP/CHF`, `AUD/CHF`).

#### Minggu 4: Senin, 21 Des – Jumat, 25 Des 2026 *(Minggu Natal — Likuiditas Tipis)*
- **Mata Uang TENANG (0 High-Impact):**
  - **AUD** *(0 Med, 0 Low — kosong)*
  - **CHF** *(1 Med [Money Supply M3], 0 Low)*
  - **NZD** *(1 Med [Money Supply M3], 1 Low)*
  - **EUR** *(5 Med, 9 Low — Consumer Confidence Flash)*
  - **GBP** *(5 Med, 8 Low — Current Account, CBI Orders)*
  - **JPY** *(8 Med, 7 Low — Services PPI, Foreign Bond Investment)*
- **Mata Uang SIBUK / DRIVER:**
  - **USD:** Core PCE Price Index & Personal Spending (Rab 23 Des 20:30 WIB), Jobless Claims.
  - **CAD:** Monthly GDP MoM (Rab 23 Des 20:30 WIB).
- **Peringatan:** Libur Natal menurunkan likuiditas bank secara signifikan; spread melebar dan pergerakan tidak representatif untuk strategi normal.

#### Minggu 5: Senin, 28 Des 2026 – Jumat, 1 Jan 2027 *(Minggu Tahun Baru — Likuiditas Tipis)*
- **Mata Uang TENANG (0 High-Impact):**
  - **CAD** *(0 Med, 0 Low)*, **NZD** *(0 Med, 2 Low)*, **AUD** *(1 Med, 4 Low)*, **GBP** *(2 Med, 2 Low)*, **JPY** *(3 Med, 4 Low)*, **EUR** *(16 Med, 21 Low — CPI Prelim Spanyol/Italia)*
- **Mata Uang SIBUK / DRIVER:**
  - **USD:** Initial Jobless Claims (Kam 31 Des 20:30 WIB), ADP Weekly.
  - **CHF:** Swiss CPI MoM/YoY (terjadwal sementara Jum 1 Jan 14:30 WIB; cek penyesuaian libur Tahun Baru).
- **Peringatan:** Libur Tahun Baru; likuiditas tipis dan rawan *gap* awal tahun.

---

### Januari – Februari 2027 (Kalender Awal — Jadwal Bank Sentral Resmi)

Karena kalender rilis makro bulanan (NFP, CPI, PMI, GDP) untuk Jan–Feb 2027 belum lengkap diterbitkan oleh penyedia data kalender per 1 Des 2026, daftar di bawah adalah **jadwal resmi rapat suku bunga bank sentral** yang sudah terkunci untuk menentukan mata uang mana yang bebas risiko keputusan suku bunga:

- **Januari 2027:**
  - **Punya rapat suku bunga:** **JPY** (BoJ: 21–22 Jan), **USD** (FOMC: 27 Jan), **CAD** (BoC: 27 Jan).
  - **Bebas rapat suku bunga sepanjang Januari:** **EUR, GBP, CHF, AUD, NZD** *(tetap cek rilis CPI/tenaga kerja bulanan mereka menjelang akhir Desember 2026)*.
- **Februari 2027:**
  - **Punya rapat suku bunga:** **EUR** (ECB: 4 Feb), **GBP** (BoE: 4 Feb), **AUD** (RBA: 9 Feb), **NZD** (RBNZ: 10 Feb).
  - **Bebas rapat suku bunga sepanjang Februari:** **USD, JPY, CHF, CAD** *(tetap cek rilis NFP/CPI/GDP bulanan mereka saat jadwal Februari terbit)*.

---

## 3. Ringkasan Cepat Minggu Tenang per Mata Uang (Desember 2026)

| Mata Uang | Minggu Bebas High-Impact di Desember 2026 | Catatan Utama |
|---|---|---|
| **USD** | **Tidak ada** (0/5 minggu) | Selalu ada Jobless Claims / NFP / FOMC / CPI / PCE |
| **EUR** | **7–11 Des**, 21–25 Des*, 28 Des–1 Jan* | Minggu **7–11 Des** paling layak dipakai (non-libur) |
| **GBP** | **30 Nov–4 Des**, 21–25 Des*, 28 Des–1 Jan* | Minggu **30 Nov–4 Des** layak sebagai Anchor lawan NFP/ISM USD |
| **JPY** | **30 Nov–4 Des**, **7–11 Des**, 21–25 Des*, 28 Des–1 Jan* | Dua minggu non-libur berturut-turut (**30 Nov–11 Des**); awas *risk-off* |
| **CHF** | **14–18 Des**, 21–25 Des* | **14–18 Des** jadi satu-satunya Anchor di minggu ECB/BoE/BoJ |
| **CAD** | 28 Des–1 Jan* | Padat (GDP/Jobs 30 Nov–4 Des, BoC 9 Des, CPI 14 Des, GDP 23 Des) |
| **AUD** | 21–25 Des*, 28 Des–1 Jan* | Padat di 3 minggu pertama (GDP 2 Des, RBA 8 Des, Jobs 17 Des) |
| **NZD** | **30 Nov–4 Des**, 21–25 Des*, 28 Des–1 Jan* | **30 Nov–4 Des** layak sebagai Anchor sebelum RBNZ 9 Des |

*(\* = minggu libur Natal / Tahun Baru — likuiditas tipis, tidak disarankan untuk backtest atau eksekusi normal.)*

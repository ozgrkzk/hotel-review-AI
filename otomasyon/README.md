# 🗺️ Google Maps Yorum Toplayıcı

Herhangi bir Google Maps işletmesinin **tüm yorumlarını** otomatik toplar, bir
SQLite veritabanında güvenle saklar ve **Excel (.xlsx) / CSV** olarak dışa aktarır.

- ✅ Binlerce yorumu tek komutla çeker
- ✅ Yorumlar toplandıkça **anında veritabanına** yazılır → çökme/kesinti olsa bile **veri kaybı yok**
- ✅ Kullanıcı adı, yorum metni, **puan (yıldız)**, tarih, beğeni, işletme yanıtı
- ✅ **Proxy** desteği (HTTP / SOCKS5) ile engelleri aşma
- ✅ Tekrar çalıştırınca kaldığı yerden devam eder (aynı yorumu iki kez eklemez)
- ✅ Tek komutla kolay çalıştırma

> **Yasal not:** Bu araç yalnızca kendi bilgisayarınızda çalışır, hiçbir veriyi
> harici sunucuya göndermez. Yorumlar herkese açık verilerdir; yine de kullanımın
> Google Hizmet Şartları ve yerel mevzuatla uyumundan siz sorumlusunuz. Rakip
> analizi, müşteri geri bildirimi ve akademik araştırma gibi amaçlar için tasarlanmıştır.

---

## 📦 Kurulum

```bash
# 1) Bağımlılıkları kur
pip install -r requirements.txt

# 2) Tarayıcıyı indir (yalnızca ilk sefer, ~150 MB)
playwright install chromium
```

Python 3.9+ gerektirir.

---

## 🚀 Hızlı Başlangıç

**1) Bir işletme URL'i ile (önerilen):**

Google Maps'te işletmeyi açın, adres çubuğundaki URL'i kopyalayın:

```bash
python main.py "https://www.google.com/maps/place/İşletme-Adı/..." --max 1000 -o rakip_yorumlar
```

**2) İşletme adıyla arama:**

```bash
python main.py --search "Starbucks Kadıköy" --sort newest --format both
```

**3) Yapılandırma dosyası ile:**

```bash
cp config.example.yaml config.yaml   # düzenleyin
python main.py --config config.yaml
```

Çıktı: `rakip_yorumlar.xlsx` (ve/veya `.csv`) + `reviews.db`

---

## ⚙️ Tüm Parametreler

| Parametre | Açıklama | Varsayılan |
|---|---|---|
| `url` / `--url` | Google Maps işletme URL'i | — |
| `--search` | İşletme adıyla ara (URL yerine) | — |
| `--max` | Maksimum yorum sayısı (`0` = hepsi) | `0` |
| `--sort` | `newest`, `relevant`, `highest`, `lowest` | `newest` |
| `--lang` | Dil kodu (`hl`). Tarih ayrıştırma için `en` önerilir | `en` |
| `--format` | `xlsx`, `csv`, `both` | `xlsx` |
| `-o, --output` | Çıktı dosyası temel adı (uzantısız) | otomatik |
| `--db` | SQLite veritabanı yolu | `reviews.db` |
| `--no-headless` | Tarayıcıyı **görünür** çalıştır (hata ayıklama) | gizli |
| `--proxy` | Proxy sunucu | — |
| `--proxy-user` / `--proxy-pass` | Proxy kimlik bilgileri | — |
| `--config` | YAML yapılandırma dosyası | — |
| `-v, --verbose` | Ayrıntılı log | açık |

---

## 🌐 Proxy Kullanımı

Büyük veri setlerinde IP engellemesini önlemek için proxy önerilir:

```bash
# HTTP proxy
python main.py "URL" --proxy "http://123.45.67.89:8080"

# Kimlik doğrulamalı
python main.py "URL" --proxy "http://ip:port" --proxy-user KULLANICI --proxy-pass PAROLA

# SOCKS5
python main.py "URL" --proxy "socks5://123.45.67.89:1080"
```

Dönüşümlü (rotating) proxy kullanıyorsanız, tek bir giriş URL'i verip sağlayıcınızın
IP rotasyonunu yapmasına izin verin.

---

## 🗃️ Nasıl Çalışır? (Veri Kaybına Karşı Güvenlik)

1. Playwright ile işletme sayfası açılır, çerez onayı geçilir, **Yorumlar** sekmesine gidilir.
2. Yorum paneli tekrar tekrar aşağı kaydırılır. Google yorumları DOM'da
   sanallaştırdığı (görünmeyenleri sildiği) için **her turda** görünen yorumlar
   çıkarılır ve **hemen SQLite'a yazılır**.
3. `review_id` benzersiz olduğundan aynı yorum iki kez kaydedilmez.
4. Yeni yorum gelmeyen birkaç turdan sonra ya da `--max` hedefine ulaşınca durur.
5. Son adımda veritabanı Excel/CSV'ye aktarılır.

Bu tasarım sayesinde işlem yarıda kesilse (Ctrl+C), tarayıcı çökse veya ağ kopsa
bile toplanan **her yorum `reviews.db` içinde kalır**. Komutu tekrar çalıştırdığınızda
kaldığı yerden devam eder.

---

## 📊 Excel Çıktısındaki Sütunlar

Kullanıcı Adı · Puan (Yıldız) · Yorum Metni · Tarih (Metin) · Tarih (Yaklaşık) ·
Beğeni · İşletme Yanıtı · Kullanıcı Yorum Sayısı · Yorum ID

> **Tarih notu:** Google yorum tarihini "3 hafta önce" gibi **göreli** verir.
> `Tarih (Metin)` ham değeri, `Tarih (Yaklaşık)` ise toplama anına göre hesaplanmış
> yaklaşık `YYYY-AA-GG` tarihini içerir (`--lang en` ile en doğru sonuç).

---

## 🩺 Sorun Giderme

| Sorun | Çözüm |
|---|---|
| `No module named 'playwright'` | `pip install -r requirements.txt && playwright install chromium` |
| Yorum bulunamadı / panel yok | `--no-headless` ile çalıştırıp sayfayı gözlemleyin; URL'in doğru işletme sayfası olduğundan emin olun |
| Turistik yer / anıt (ör. kule, müze) 0 yorum | Bazı "landmark" sayfalarında ayrı **Reviews sekmesi olmaz** (sadece Overview/About). Bunun yerine o mekanın restoran/kafe gibi işletme kaydını arayın |
| Yorum metni boş görünüyor | Normaldir — Google'da birçok yorum **yalnızca yıldız** puanıdır, metin içermez |
| Az yorum geldi, erken durdu | `scroll_pause` değerini (config) artırın (yavaş internet) veya `max_stale_rounds`'u yükseltin |
| IP engellendi / CAPTCHA | Proxy kullanın, `scroll_pause`'u artırın, daha küçük partiler halinde çekin |
| Türkçe karakter bozuk (CSV) | Excel'de "UTF-8" ile açın (dosya zaten BOM'lu kaydedilir) |

Google zaman zaman sayfa yapısını değiştirir. Sınıf adları değişirse
`scraper/browser_scraper.py` içindeki `_EXTRACT_JS` seçicilerini güncelleyin
(kod birden çok yedek seçici kullanır).

---

## 📁 Proje Yapısı

```
otomasyon/
├── main.py                     # Ana çalıştırıcı (CLI)
├── requirements.txt
├── config.example.yaml         # Örnek yapılandırma
└── scraper/
    ├── config.py               # Argüman/YAML yapılandırma
    ├── db.py                   # SQLite depolama (artımlı, dedup)
    ├── browser_scraper.py      # Playwright toplama motoru
    ├── exporter.py             # Excel/CSV dışa aktarım
    └── utils.py                # Tarih/puan ayrıştırma, log
```

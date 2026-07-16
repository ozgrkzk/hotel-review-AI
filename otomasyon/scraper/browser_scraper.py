"""Playwright ile Google Maps yorum toplama.

Strateji:
  1) İşletme sayfasını aç (URL ya da arama).
  2) Çerez/onay ekranını geç.
  3) 'Yorumlar' sekmesine geç ve sıralamayı ayarla.
  4) Yorum panelini tekrar tekrar kaydır (Google DOM'u sanallaştırır),
     her turda görünen yorumları çıkar ve DB'ye yaz (artımlı, kayıpsız).
  5) Yeni yorum gelmeyen belirli sayıda tur sonra ya da hedefe ulaşınca dur.
"""

from __future__ import annotations

import platform
import re
from datetime import datetime
from urllib.parse import unquote_plus

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

from .config import Config
from .db import ReviewDB
from .utils import get_logger, relative_date_to_absolute, parse_rating, slugify


# Sayfa içinde çalışıp yorum kartlarını yapısal olarak çıkaran JS.
# Google'ın karışık CSS sınıfları sık değiştiği için birden çok yedek seçici
# + aria-label + data-* öznitelikleri kullanılır (dayanıklılık için).
_EXTRACT_JS = r"""
() => {
  // Önce gerçek yorum kartı sınıfı (.jftiEf), yoksa genel data-review-id
  let cards = document.querySelectorAll('div.jftiEf[data-review-id]');
  if (!cards.length) cards = document.querySelectorAll('div[data-review-id]');
  const pick = (el, sels) => {
    for (const s of sels) { const n = el.querySelector(s); if (n) return n; }
    return null;
  };
  const out = [];
  cards.forEach(el => {
    const id = el.getAttribute('data-review-id');
    if (!id) return;

    // Yazar
    const authorEl = pick(el, ['.d4r55', '.TSUbDb', 'button[data-href] div']);
    const author = authorEl ? authorEl.textContent.trim() : null;

    // Yazar yorum sayısı (opsiyonel, "12 reviews" gibi)
    const arEl = pick(el, ['.RfnDt', '.A503be']);
    const authorReviews = arEl ? arEl.textContent.trim() : null;

    // Puan: (1) yıldız aria-label "x stars"/"x yıldız", ya da
    //       (2) otel/konaklama yorumlarındaki "5/5" metni (.fzvQIb)
    let ratingAria = null;
    const rEl = pick(el, ['.kvMYJc', '[role="img"][aria-label*="star"]',
                          '[role="img"][aria-label*="yıldız"]', '[aria-label*="star"]']);
    if (rEl) {
      ratingAria = rEl.getAttribute('aria-label');
    } else {
      // "5/5" biçimini ara
      const scoreEl = pick(el, ['.fzvQIb']);
      if (scoreEl && /^\d(\.\d)?\s*\/\s*5$/.test(scoreEl.textContent.trim())) {
        ratingAria = scoreEl.textContent.trim();  // örn "5/5" -> parse_rating 5.0 çıkarır
      } else {
        // Son çare: kart içinde herhangi bir "N/5" span'i
        const spans = el.querySelectorAll('span');
        for (const s of spans) {
          const t = s.textContent.trim();
          if (/^\d(\.\d)?\s*\/\s*5$/.test(t)) { ratingAria = t; break; }
        }
      }
    }

    // Tarih (göreli)
    const dEl = pick(el, ['.rsqaWe', '.dehysf', '.xRkPPb']);
    const dateText = dEl ? dEl.textContent.trim() : null;

    // Yorum metni: DİKKAT - işletme sahibinin yanıtı da .wiI7pd sınıfını kullanır
    // ve yanıt kutusu (.CDe7pd) içindedir. Bu yüzden .CDe7pd İÇİNDE OLMAYAN ilk
    // .wiI7pd alınır. Böylece yorumu boş olan kayıtlar boş kalır (sahibin yanıtı
    // yanlışlıkla yorum metni sanılmaz).
    let text = '';
    for (const w of el.querySelectorAll('.wiI7pd')) {
      if (!w.closest('.CDe7pd')) { text = w.textContent.trim(); break; }
    }

    // Beğeni sayısı (opsiyonel)
    const likeEl = pick(el, ['.pkWtMe', '[aria-label*="helpful"]']);
    let likes = null;
    if (likeEl) { const m = likeEl.textContent.match(/\d+/); if (m) likes = parseInt(m[0]); }

    // İşletme yanıtı: yanıt kutusu (.CDe7pd) içindeki .wiI7pd
    const orEl = el.querySelector('.CDe7pd .wiI7pd');
    const ownerResp = orEl ? orEl.textContent.trim() : null;

    out.push({ id, author, authorReviews, ratingAria, dateText, text, likes, ownerResp });
  });
  return out;
}
"""


class GoogleMapsReviewScraper:
    def __init__(self, config: Config):
        self.cfg = config
        self.log = get_logger(verbose=config.verbose)
        self.business_name = ""   # ilk sıralama turunda URL/sayfadan belirlenir

    # ------------------------------------------------------------------ public
    def run(self) -> str:
        """Tüm akışı çalıştırır; toplanan işletme adını (DB anahtarı) döndürür."""
        with sync_playwright() as pw:
            browser, context = self._launch(pw)
            page = context.new_page()
            page.set_default_timeout(self.cfg.timeout)

            try:
                # Google tek bir sıralamada belli bir sayıdan sonra daha fazla yorum
                # yüklemeyi durdurur. --all-sorts ile FARKLI sıralamalar tek tek
                # gezilir; her sıralama farklı bir yorum kümesi gösterir ve hepsi
                # aynı DB'ye (review_id ile tekrarsız) yazılınca toplam artar.
                if self.cfg.all_sorts:
                    sorts = ["newest", "relevant", "highest", "lowest"]
                else:
                    sorts = [self.cfg.sort]

                for idx, srt in enumerate(sorts):
                    if len(sorts) > 1:
                        self.log.info("═══ Sıralama turu %d/%d: %s ═══",
                                      idx + 1, len(sorts), srt)
                    # Her sıralama için sayfayı taze aç (kaydırılmış durum/boş panel
                    # sorunlarını önler)
                    self._open_business(page)
                    self._dismiss_consent(page)
                    self._goto_reviews_tab(page)
                    if not self.business_name:
                        self.business_name = self._read_business_name(page)
                    self._set_sort(page, srt)
                    self._collect(page)
            finally:
                context.close()
                browser.close()
        return self.business_name

    # ----------------------------------------------------------------- browser
    def _launch(self, pw):
        proxy = self.cfg.proxy.to_playwright()
        if proxy:
            self.log.info("Proxy kullanılıyor: %s", proxy["server"])
        is_macos = platform.system() == "Darwin"
        if is_macos:
            ua = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/122.0.0.0 Safari/537.36")
        else:
            ua = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/122.0.0.0 Safari/537.36")

        browser = pw.chromium.launch(headless=self.cfg.headless, proxy=proxy)
        context = browser.new_context(
            locale=self.cfg.lang,
            user_agent=ua,
            viewport={"width": 1280, "height": 900},
        )
        # Onay ekranını atlamak için çerez enjekte et
        context.add_cookies([{
            "name": "SOCS", "value": "CAISNQgQEitib3E",
            "domain": ".google.com", "path": "/",
        }])
        return browser, context

    def _clean_place_url(self, url: str) -> str:
        """
        Google Maps'ten kopyalanan şişkin URL'ler bazen (özellikle otellerde)
        Google tarafından reddedilip boş sayfaya yönlendirilir. URL içinden
        işletme kimliği (feature id) + koordinatı çıkarıp GARANTİ çalışan,
        yorumları doğrudan açan (!1b1) sade bir URL yeniden kurulur.
        Gerekli parçalar yoksa URL olduğu gibi bırakılır.
        """
        fid = re.search(r"!1s(0x[0-9a-fA-F]+:0x[0-9a-fA-F]+)", url)
        ll = re.search(r"!3d(-?[\d.]+)!4d(-?[\d.]+)", url)
        if not (fid and ll):
            return url  # place URL değil ya da beklenen parçalar yok
        name_m = re.search(r"/maps/place/([^/@]+)", url)
        gid = re.search(r"!16s(%2[Ff][^!?&]+)", url)
        name = name_m.group(1) if name_m else "place"
        lat, lng = ll.group(1), ll.group(2)
        data = (f"!4m11!3m10!1s{fid.group(1)}!5m2!4m1!1i2!8m2"
                f"!3d{lat}!4d{lng}!9m1!1b1")
        if gid:
            data += f"!16s{gid.group(1)}"
        clean = f"https://www.google.com/maps/place/{name}/@{lat},{lng},17z/data={data}"
        if clean != url:
            self.log.info("URL sadeleştirildi (garanti yorum görünümü).")
        return clean

    def _open_business(self, page):
        if self.cfg.url:
            url = self._with_lang(self._clean_place_url(self.cfg.url))
            self.log.info("Sayfa açılıyor: %s", url)
            page.goto(url, wait_until="domcontentloaded")
        elif self.cfg.search:
            q = self.cfg.search.replace(" ", "+")
            url = f"https://www.google.com/maps/search/{q}?hl={self.cfg.lang}"
            self.log.info("Aranıyor: %s", self.cfg.search)
            page.goto(url, wait_until="domcontentloaded")
            self._click_first_search_result(page)
        else:
            raise ValueError("URL veya --search verilmeli.")

    def _with_lang(self, url: str) -> str:
        # Protokol yoksa ekle (kullanıcı "google.com/..." yapıştırırsa)
        if not url.startswith(("http://", "https://")):
            url = "https://" + url.lstrip("/")
        sep = "&" if "?" in url else "?"
        if "hl=" in url:
            return url
        return f"{url}{sep}hl={self.cfg.lang}"

    def _click_first_search_result(self, page):
        try:
            page.wait_for_selector("a.hfpxzc", timeout=8000)
            page.locator("a.hfpxzc").first.click()
            page.wait_for_timeout(2500)
        except PWTimeout:
            self.log.debug("Tek sonuç doğrudan işletme sayfasına yönlenmiş olabilir.")

    def _dismiss_consent(self, page):
        """Google onay/çerez ekranı çıkarsa 'Reddet'i seç (gizlilik dostu)."""
        for label in ["Reject all", "Tümünü reddet", "Reddet", "Alle ablehnen"]:
            try:
                btn = page.get_by_role("button", name=label)
                if btn.count() > 0:
                    btn.first.click(timeout=3000)
                    self.log.info("Onay ekranı geçildi (reddedildi).")
                    page.wait_for_timeout(1500)
                    return
            except Exception:
                continue

    def _goto_reviews_tab(self, page):
        # Sekmelerin yüklenmesini bekle
        try:
            page.wait_for_selector('button[role="tab"], [role="tab"]', timeout=15000)
        except PWTimeout:
            self.log.debug("Sekmeler görünmedi; devam ediliyor.")
        page.wait_for_timeout(1500)

        # aria-label'ında 'Review'/'Yorum' geçen sekmeyi bul ve tıkla
        # (debug ile doğrulanmış dayanıklı yöntem)
        tabs = page.locator('[role="tab"]')
        n = tabs.count()
        clicked = False
        for i in range(n):
            al = (tabs.nth(i).get_attribute("aria-label") or "") + " " + \
                 (tabs.nth(i).inner_text() if tabs.nth(i).count() else "")
            if "Review" in al or "Yorum" in al or "Avis" in al:
                try:
                    tabs.nth(i).click(timeout=5000)
                    clicked = True
                    self.log.info("'Yorumlar' sekmesine geçildi.")
                    break
                except Exception as e:
                    self.log.debug("Sekme tıklanamadı: %s", e)

        if not clicked:
            self.log.warning("Ayrı 'Yorumlar' sekmesi yok; sayfa zaten yorumları "
                             "gösteriyor olabilir (ör. otel/turistik yer).")

        self._wait_for_cards(page)
        page.wait_for_timeout(1000)

    _CARD_SEL = "div.jftiEf[data-review-id], div[data-review-id]"

    # Sayfadaki TÜM kaydırılabilir panelleri sonuna kadar kaydırır. Otel/konaklama
    # gibi düzenlerde yorumlar bölümü ancak yan panel aşağı kaydırılınca (tembel)
    # yüklenir; hangi panel olduğunu bilmeden hepsini dürteriz.
    _SCROLL_ALL_JS = r"""
    () => {
      let scrolled = 0;
      document.querySelectorAll('div').forEach(el => {
        const st = getComputedStyle(el);
        if (/(auto|scroll)/.test(st.overflowY) && el.scrollHeight > el.clientHeight + 60) {
          el.scrollTo(0, el.scrollHeight);
          scrolled++;
        }
      });
      return scrolled;
    }
    """

    def _wait_for_cards(self, page, attempts: int = 6) -> bool:
        """
        Yorum kartlarının yüklenmesini bekler. Gelmezse sayfadaki tüm panelleri
        kaydırıp tekrar dener (otel/konaklama düzeninde yorumlar aşağıda tembel
        yüklenir; ayrıca yavaş yükleme / geçici throttle durumlarına dayanıklılık).
        """
        for i in range(attempts):
            try:
                page.wait_for_selector(self._CARD_SEL, timeout=6000)
                self.log.info("Yorum kartları yüklendi.")
                return True
            except PWTimeout:
                # Tek denemeler: paneli kaydır (restoran/kafe gibi yerlerde yorumlar
                # tembel yüklenir). Çift denemeler: sayfayı yeniden yükle (otellerde
                # !1b1 yorumları rastgele yükler; reload çoğu kez düzeltir).
                if i % 2 == 0:
                    self.log.debug("Kartlar yok (deneme %d/%d), paneller kaydırılıyor.",
                                   i + 1, attempts)
                    try:
                        page.evaluate(self._SCROLL_ALL_JS)
                    except Exception:
                        page.mouse.wheel(0, 3000)
                    page.wait_for_timeout(2500)
                else:
                    self.log.debug("Kartlar yok (deneme %d/%d), sayfa yeniden yükleniyor.",
                                   i + 1, attempts)
                    try:
                        page.reload(wait_until="domcontentloaded")
                    except Exception:
                        pass
                    page.wait_for_timeout(4000)
        self.log.warning("Yorum kartları görünmedi. Neden: işletmede yorum olmayabilir, "
                         "sayfa yavaş yüklendi ya da IP geçici olarak sınırlandı "
                         "(proxy denemeyi düşünün).")
        return False

    def _read_business_name(self, page) -> str:
        """
        İşletme kimliğini (DB'de dedup anahtarı) belirler. ÖNCELİK URL'den okumaktır:
        her işletmenin URL'i benzersizdir ve her çalıştırmada aynı kalır. Sayfadaki
        h1 başlığı bazen (yeniden yükleme/yavaş render) okunamıyor ve eskiden 'isletme'
        yedeğine düşülüyordu — bu da FARKLI otelleri aynı işletme sanmaya yol açıyordu.
        """
        # 1) URL'deki /maps/place/<AD>/ kısmından (en güvenilir, benzersiz)
        if self.cfg.url:
            m = re.search(r"/maps/place/([^/@?]+)", self.cfg.url)
            if m:
                name = unquote_plus(m.group(1)).strip()
                if name and name.lower() != "place":
                    self.log.info("İşletme: %s", name)
                    return name

        # 2) Sayfa başlığı (arama ile gelindiyse URL'de ad olmayabilir)
        for sel in ["h1.DUwDvf", "h1"]:
            try:
                el = page.locator(sel).first
                if el.count() > 0:
                    name = el.inner_text(timeout=3000).strip()
                    if name and name.lower() not in ("results", "sonuçlar"):
                        self.log.info("İşletme: %s", name)
                        return name
            except Exception:
                continue

        # 3) Arama terimi (benzersiz), yoksa URL'deki işletme kimliği (feature id)
        if self.cfg.search:
            return self.cfg.search
        if self.cfg.url:
            fid = re.search(r"!1s(0x[0-9a-fA-F]+:0x[0-9a-fA-F]+)", self.cfg.url)
            if fid:
                return f"isletme-{fid.group(1)}"
        return "isletme"

    def _set_sort(self, page, sort: str | None = None):
        sort = sort or self.cfg.sort
        sort_map = {
            "newest": ["Newest", "En yeni"],
            "highest": ["Highest rating", "En yüksek puan"],
            "lowest": ["Lowest rating", "En düşük puan"],
            "relevant": ["Most relevant", "En alakalı"],
        }
        if sort == "relevant":
            return  # varsayılan (zaten en alakalı)

        cards_before = page.locator(self._CARD_SEL).count()
        try:
            # Sıralama açıcı butonu: ÖNCE mevcut sıralama etiketi ("Most relevant"),
            # sonra genel "Sort". Otellerde ayrı bir "Sort" butonu yorum panelini
            # boşaltıyor; doğru açıcı mevcut sıralama etiketidir.
            opened = False
            for name in ["Most relevant", "En alakalı", "Sort reviews", "Sırala", "Sort"]:
                btn = page.get_by_role("button", name=name, exact=True)
                if btn.count() == 0:
                    btn = page.get_by_role("button", name=name)
                if btn.count() > 0:
                    btn.first.click(timeout=3000)
                    page.wait_for_timeout(1000)
                    # Menü gerçekten açıldı mı? (menü öğesi görünmeli)
                    if page.get_by_role("menuitemradio").count() > 0 or \
                       page.get_by_role("menuitem").count() > 0:
                        opened = True
                        break
                    # Açılmadıysa yanlış buton olabilir; ESC ile kapat, sıradakini dene
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(300)

            if opened:
                for label in sort_map.get(sort, []):
                    item = page.get_by_role("menuitemradio", name=label)
                    if item.count() == 0:
                        item = page.get_by_role("menuitem", name=label)
                    if item.count() > 0:
                        item.first.click(timeout=3000)
                        self.log.info("Sıralama: %s", sort)
                        page.wait_for_timeout(2000)
                        break
        except Exception as e:
            self.log.debug("Sıralama ayarlanamadı (%s), varsayılanla devam.", e)

        # GÜVENLİK AĞI: sıralama denemesi yorum panelini boşalttıysa (bazı otel
        # düzenlerinde olur) sayfayı yeniden yükleyip yorumları geri getir. Böylece
        # veri toplama asla sıralama yüzünden başarısız olmaz (sıra varsayılana döner).
        try:
            if cards_before > 0 and page.locator(self._CARD_SEL).count() == 0:
                self.log.warning("Sıralama paneli boşalttı; sayfa yeniden yükleniyor "
                                 "(varsayılan sırayla devam).")
                page.reload(wait_until="domcontentloaded")
                self._wait_for_cards(page)
        except Exception:
            pass

    # ---------------------------------------------------------------- scrolling
    # Bir yorum kartından yukarı çıkıp gerçekten kaydırılabilen (overflow) ilk
    # atayı bulur. Sınıf adları değişse de çalışır (yapısal tespit).
    _FIND_SCROLLER_JS = r"""
    () => {
      const card = document.querySelector('div.jftiEf[data-review-id]')
                 || document.querySelector('div[data-review-id]');
      if (!card) return false;
      let el = card.parentElement;
      while (el && el !== document.body) {
        const st = getComputedStyle(el);
        if (/(auto|scroll)/.test(st.overflowY) && el.scrollHeight > el.clientHeight + 40) {
          el.setAttribute('data-scroller', '1');
          return true;
        }
        el = el.parentElement;
      }
      return false;
    }
    """

    def _feed_locator(self, page):
        """Kaydırılacak yorum panelini bul (önce yapısal, sonra sınıf tabanlı)."""
        try:
            if page.evaluate(self._FIND_SCROLLER_JS):
                loc = page.locator('[data-scroller="1"]')
                if loc.count() > 0:
                    return loc.first
        except Exception as e:
            self.log.debug("Yapısal kaydırıcı tespiti başarısız: %s", e)

        for sel in ['div[role="feed"]', 'div.m6QErb.DxyBCb', 'div.DxyBCb']:
            loc = page.locator(sel)
            if loc.count() > 0:
                return loc.first
        return None

    _MORE_SEL = ('button.w8nwRe, button[aria-label*="See more"], '
                 'button[aria-label*="Daha fazla"], '
                 'button[jsaction*="review.expandReview"]')

    def _expand_more_buttons(self, page):
        """
        'Daha fazla / See more' butonlarına basıp uzun yorumların tamamını açar.
        İki tur yapılır (arada kısa bekleme): ilk tur görünür kartları açar, ikinci
        tur bu sırada render olan/kaçan kartları yakalar. Açılmış bir yoruma tekrar
        basmak GÜVENLİDİR (buton 'See less'e döner, jsaction değişir, metin kapanmaz).
        """
        for _ in range(2):
            try:
                page.eval_on_selector_all(
                    self._MORE_SEL, "els => els.forEach(b => b.click())")
            except Exception:
                break
            page.wait_for_timeout(350)

    def _collect(self, page):
        db = ReviewDB(self.cfg.db_path)
        target = self.cfg.max_reviews
        seen_ids = db.existing_ids(self.business_name)
        start_count = len(seen_ids)
        if start_count:
            self.log.info("DB'de bu işletmeye ait %d mevcut yorum var (atlanacak).", start_count)

        feed = self._feed_locator(page)
        if feed is None:
            self.log.error("Yorum paneli bulunamadı. Sayfa yapısı değişmiş olabilir.")
            db.close()
            return

        stale_rounds = 0
        total_new = 0
        round_no = 0
        dom_seen = set()    # bu oturumda DOM'da görülen TÜM yorum id'leri (ilerleme ölçütü)

        while True:
            round_no += 1
            self._expand_more_buttons(page)
            raw = page.evaluate(_EXTRACT_JS)

            dom_before = len(dom_seen)
            batch = []          # bu turda İLK kez görülen yeni yorumlar
            visible = []        # bu turda görünen TÜM yorumlar (metin güncellemesi için)
            for item in raw:
                dom_seen.add(item["id"])
                norm = self._normalize(item)
                visible.append(norm)
                if item["id"] not in seen_ids:
                    seen_ids.add(item["id"])
                    batch.append(norm)

            added = db.upsert_many(batch)
            # Bir önceki turda kısa (kesik) kaydedilmiş ama şimdi 'More' ile açılmış
            # yorumların tam metnini güncelle (yalnızca daha uzunsa yazar).
            db.update_longer(visible)
            total_new += added

            # İlerleme = DOM'da bu turda yeni görülen kart sayısı (DB'de zaten kayıtlı
            # olsa bile). Böylece 'devam' (resume) sırasında önceden toplanmış yorumların
            # arasından kaydırıp henüz toplanmamış olanlara ulaşabiliriz. Sayaç yalnızca
            # DOM büyümeyi durdurunca (gerçekten dibe gelince) artar.
            dom_progress = len(dom_seen) - dom_before
            if dom_progress == 0:
                stale_rounds += 1
            else:
                stale_rounds = 0
            if added:
                self.log.info("Tur %d | +%d yeni | toplam yeni: %d",
                              round_no, added, total_new)

            # Durma koşulları
            if target and (start_count + total_new) >= target:
                self.log.info("Hedef yorum sayısına ulaşıldı (%d).", target)
                break
            if stale_rounds >= self.cfg.max_stale_rounds:
                self.log.info("Yeni yorum gelmiyor; toplama tamamlandı.")
                break

            # Paneli en alta kaydır
            try:
                feed.evaluate("el => el.scrollTo(0, el.scrollHeight)")
            except Exception:
                page.mouse.wheel(0, 3000)
            page.wait_for_timeout(int(self.cfg.scroll_pause * 1000))

        # Son temizlik: döngü bittiğinde (özellikle hedefe ulaşınca) son turun
        # kartları ikinci bir açma geçişi alamamış olabilir. Görünen tüm yorumları
        # bir kez daha açıp tam metinleriyle güncelle.
        try:
            self._expand_more_buttons(page)
            page.wait_for_timeout(500)
            final = [self._normalize(it) for it in page.evaluate(_EXTRACT_JS)]
            fixed = db.update_longer(final)
            if fixed:
                self.log.info("Son temizlik: %d yorumun tam metni güncellendi.", fixed)
        except Exception as e:
            self.log.debug("Son temizlik geçişi atlandı: %s", e)

        db_total = db.count(self.business_name)
        self.log.info("BİTTİ | Bu oturumda %d yeni, DB'de toplam %d yorum.",
                      total_new, db_total)
        db.close()

    # --------------------------------------------------------------- normalize
    def _normalize(self, item: dict) -> dict:
        now = datetime.now()
        date_text = item.get("dateText")
        if date_text:
            # "16 hours ago on Google" -> "16 hours ago" (kaynak ekini temizle)
            date_text = date_text.split(" on ")[0].strip()
        return {
            "review_id": item["id"],
            "business": self.business_name,
            "place_url": self.cfg.url or self.cfg.search,
            "author": item.get("author"),
            "author_reviews": item.get("authorReviews"),
            "rating": parse_rating(item.get("ratingAria")),
            "date_text": date_text,
            "date_approx": relative_date_to_absolute(date_text or "", now),
            "review_text": item.get("text") or "",
            "likes": item.get("likes"),
            "owner_response": item.get("ownerResp"),
            "scraped_at": now.isoformat(timespec="seconds"),
        }

#!/usr/bin/env python3
"""Google Maps Yorum Toplama - Ana Çalıştırıcı.

Örnek kullanımlar:
    python main.py "https://www.google.com/maps/place/..." --max 500 -o cikti
    python main.py --search "Starbucks Kadıköy" --sort newest --format both
    python main.py --config config.yaml

Kurulum (ilk sefer):
    pip install -r requirements.txt
    playwright install chromium

Not (macOS): playwright install chromium ile gelen headless Chromium çalışır.
    --no-headless ile görünür tarayıcı da kullanılabilir.
"""

from __future__ import annotations

import sys

from scraper.config import Config
from scraper.db import ReviewDB
from scraper.exporter import export
from scraper.utils import get_logger, slugify


def main() -> int:
    cfg = Config.from_args()
    log = get_logger(verbose=cfg.verbose)

    if not cfg.url and not cfg.search:
        log.error("Bir Google Maps URL'i ya da --search parametresi vermelisiniz.")
        log.error("Örnek: python main.py \"https://maps.google.com/...\" --max 500")
        return 2

    log.info("Yapılandırma: %s", cfg.as_dict())

    # Tarayıcı modülünü burada içe aktar (playwright yalnızca toplama için gerekli)
    try:
        from scraper.browser_scraper import GoogleMapsReviewScraper
    except ModuleNotFoundError:
        log.error("Playwright kurulu değil. Kurulum için:")
        log.error("    pip install -r requirements.txt")
        log.error("    playwright install chromium")
        return 3

    # 1) Yorumları topla (artımlı olarak DB'ye yazılır)
    scraper = GoogleMapsReviewScraper(cfg)
    try:
        business = scraper.run()
    except KeyboardInterrupt:
        log.warning("Kullanıcı durdurdu. Toplanan veriler DB'de güvende.")
        business = scraper.business_name
    except Exception as e:
        log.exception("Toplama sırasında hata: %s", e)
        log.info("Şimdiye kadar toplananları dışa aktarmayı deniyorum...")
        business = scraper.business_name

    # 2) DB'den oku ve dışa aktar
    db = ReviewDB(cfg.db_path)
    rows = db.fetch_all(business)
    db.close()

    if not rows:
        log.warning("Dışa aktarılacak yorum bulunamadı.")
        return 1

    base = cfg.output or f"yorumlar_{slugify(business)}"
    paths = export(rows, base, cfg.export_format, sheet_title=business)

    log.info("✔ %d yorum dışa aktarıldı:", len(rows))
    for p in paths:
        log.info("   → %s", p)
    log.info("Veritabanı: %s", cfg.db_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Yardımcı fonksiyonlar: log, tarih ayrıştırma, isim temizleme."""

from __future__ import annotations

import logging
import re
import sys
from datetime import datetime, timedelta


def get_logger(name: str = "gmaps", verbose: bool = True) -> logging.Logger:
    """Renkli/basit konsol logger döndürür (tekrar handler eklemez)."""
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%H:%M:%S")
    )
    logger.addHandler(handler)
    return logger


# İngilizce (hl=en) göreli tarih ifadeleri için birim -> gün katsayısı
_UNIT_DAYS = {
    "second": 1 / 86400,
    "minute": 1 / 1440,
    "hour": 1 / 24,
    "day": 1,
    "week": 7,
    "month": 30,
    "year": 365,
}


def relative_date_to_absolute(text: str, reference: datetime | None = None) -> str | None:
    """
    "3 weeks ago", "a month ago", "just now" gibi İngilizce göreli tarihi
    yaklaşık YYYY-MM-DD mutlak tarihe çevirir. Ayrıştırılamazsa None döner.

    Not: Google göreli tarih verdiği için sonuç YAKLAŞIKtır; ham metin
    ayrıca 'date_text' sütununda saklanır.
    """
    if not text:
        return None
    ref = reference or datetime.now()
    t = text.strip().lower()

    if "just now" in t or "moment" in t:
        return ref.strftime("%Y-%m-%d")

    m = re.search(r"(a|an|\d+)\s+(second|minute|hour|day|week|month|year)s?\s+ago", t)
    if not m:
        return None

    qty_raw, unit = m.group(1), m.group(2)
    qty = 1 if qty_raw in ("a", "an") else int(qty_raw)
    days = qty * _UNIT_DAYS.get(unit, 0)
    return (ref - timedelta(days=days)).strftime("%Y-%m-%d")


def parse_rating(aria: str | None) -> float | None:
    """'4 stars' / '4,5 yıldız' gibi aria-label metninden puanı çeker."""
    if not aria:
        return None
    m = re.search(r"([\d]+[.,]?\d*)", aria)
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", "."))
    except ValueError:
        return None


def slugify(text: str, maxlen: int = 60) -> str:
    """Dosya adı için güvenli slug üretir."""
    text = re.sub(r"[^\w\s-]", "", text, flags=re.UNICODE).strip().lower()
    text = re.sub(r"[\s_-]+", "-", text)
    return (text[:maxlen] or "isletme").strip("-")

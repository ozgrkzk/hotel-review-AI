"""SQLite depolama katmanı.

Her yorum toplandığı anda veritabanına yazılır (artımlı). Böylece işlem
yarıda kesilse/çökme olsa bile toplanan veriler kaybolmaz. review_id benzersiz
olduğundan aynı yorum tekrar eklenmez (INSERT OR IGNORE).
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path


SCHEMA = """
CREATE TABLE IF NOT EXISTS reviews (
    review_id      TEXT PRIMARY KEY,
    business       TEXT,
    place_url      TEXT,
    author         TEXT,
    author_reviews TEXT,
    rating         REAL,
    date_text      TEXT,
    date_approx    TEXT,
    review_text    TEXT,
    likes          INTEGER,
    owner_response TEXT,
    scraped_at     TEXT
);
CREATE INDEX IF NOT EXISTS idx_business ON reviews(business);
"""

COLUMNS = [
    "review_id", "business", "place_url", "author", "author_reviews",
    "rating", "date_text", "date_approx", "review_text", "likes",
    "owner_response", "scraped_at",
]


class ReviewDB:
    def __init__(self, path: str = "reviews.db"):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def upsert_many(self, rows: list[dict]) -> int:
        """Yeni yorumları ekler; zaten var olanları atlar. Eklenen sayıyı döndürür."""
        if not rows:
            return 0
        now = datetime.now().isoformat(timespec="seconds")
        payload = []
        for r in rows:
            r.setdefault("scraped_at", now)
            payload.append(tuple(r.get(c) for c in COLUMNS))

        placeholders = ",".join("?" * len(COLUMNS))
        cur = self.conn.executemany(
            f"INSERT OR IGNORE INTO reviews ({','.join(COLUMNS)}) VALUES ({placeholders})",
            payload,
        )
        self.conn.commit()
        return cur.rowcount if cur.rowcount != -1 else 0

    def update_longer(self, rows: list[dict]) -> int:
        """
        Aynı yoruma ait daha UZUN bir metin geldiyse günceller (kesik kaydedilip
        sonra 'Daha fazla' ile açılan uzun yorumları düzeltmek için). Yalnızca yeni
        metin mevcuttan uzunsa yazar; kısa/boş metin mevcut tam metnin üstüne yazmaz.
        """
        payload = [
            {"txt": r["review_text"], "resp": r.get("owner_response"), "id": r["review_id"]}
            for r in rows if r.get("review_text")
        ]
        if not payload:
            return 0
        cur = self.conn.executemany(
            "UPDATE reviews SET review_text = :txt, "
            "owner_response = COALESCE(:resp, owner_response) "
            "WHERE review_id = :id AND length(:txt) > length(review_text)",
            payload,
        )
        self.conn.commit()
        return cur.rowcount if cur.rowcount != -1 else 0

    def count(self, business: str | None = None) -> int:
        if business:
            cur = self.conn.execute(
                "SELECT COUNT(*) FROM reviews WHERE business=?", (business,)
            )
        else:
            cur = self.conn.execute("SELECT COUNT(*) FROM reviews")
        return cur.fetchone()[0]

    def existing_ids(self, business: str | None = None) -> set[str]:
        if business:
            cur = self.conn.execute(
                "SELECT review_id FROM reviews WHERE business=?", (business,)
            )
        else:
            cur = self.conn.execute("SELECT review_id FROM reviews")
        return {row[0] for row in cur.fetchall()}

    def fetch_all(self, business: str | None = None) -> list[dict]:
        if business:
            cur = self.conn.execute(
                "SELECT * FROM reviews WHERE business=? ORDER BY date_approx DESC",
                (business,),
            )
        else:
            cur = self.conn.execute("SELECT * FROM reviews ORDER BY date_approx DESC")
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]

    def close(self) -> None:
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

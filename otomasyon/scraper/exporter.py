"""Veritabanındaki yorumları Excel (.xlsx) ve/veya CSV'ye aktarır."""

from __future__ import annotations

import csv
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter


# (db sütun adı, Excel başlığı, genişlik)
FIELDS = [
    ("author", "Kullanıcı Adı", 22),
    ("rating", "Puan (Yıldız)", 12),
    ("review_text", "Yorum Metni", 70),
    ("date_text", "Tarih (Metin)", 16),
    ("date_approx", "Tarih (Yaklaşık)", 16),
    ("likes", "Beğeni", 8),
    ("owner_response", "İşletme Yanıtı", 40),
    ("author_reviews", "Kullanıcı Yorum Sayısı", 14),
    ("review_id", "Yorum ID", 30),
]


def export_csv(rows: list[dict], path: str) -> str:
    path = str(Path(path).with_suffix(".csv"))
    with open(path, "w", newline="", encoding="utf-8-sig") as f:  # utf-8-sig: Excel Türkçe uyumu
        writer = csv.writer(f)
        writer.writerow([h for _, h, _ in FIELDS])
        for r in rows:
            writer.writerow([r.get(k, "") for k, _, _ in FIELDS])
    return path


def export_xlsx(rows: list[dict], path: str, sheet_title: str = "Yorumlar") -> str:
    path = str(Path(path).with_suffix(".xlsx"))
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_title[:31] or "Yorumlar"

    header_fill = PatternFill("solid", fgColor="1A73E8")
    header_font = Font(color="FFFFFF", bold=True)

    # Başlık satırı
    for col_idx, (_, header, width) in enumerate(FIELDS, start=1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(vertical="center", horizontal="center")
        ws.column_dimensions[get_column_letter(col_idx)].width = width

    # Veri satırları
    for row_idx, r in enumerate(rows, start=2):
        for col_idx, (key, _, _) in enumerate(FIELDS, start=1):
            val = r.get(key, "")
            cell = ws.cell(row=row_idx, column=col_idx, value=val)
            if key in ("review_text", "owner_response"):
                cell.alignment = Alignment(wrap_text=True, vertical="top")

    ws.freeze_panes = "A2"          # başlık sabit
    ws.auto_filter.ref = ws.dimensions  # sütunlara filtre
    wb.save(path)
    return path


def export(rows: list[dict], base_path: str, fmt: str, sheet_title: str = "Yorumlar") -> list[str]:
    """fmt: 'xlsx' | 'csv' | 'both'. Yazılan dosya yollarını döndürür."""
    out = []
    if fmt in ("xlsx", "both"):
        out.append(export_xlsx(rows, base_path, sheet_title))
    if fmt in ("csv", "both"):
        out.append(export_csv(rows, base_path))
    return out

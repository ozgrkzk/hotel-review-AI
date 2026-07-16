"""Yapılandırma: CLI argümanları > YAML dosyası > varsayılanlar."""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field, asdict
from pathlib import Path

try:
    import yaml
except ImportError:  # PyYAML yoksa YAML config devre dışı
    yaml = None


@dataclass
class ProxyConfig:
    server: str | None = None       # örn: http://1.2.3.4:8080  veya  socks5://host:port
    username: str | None = None
    password: str | None = None

    def to_playwright(self) -> dict | None:
        if not self.server:
            return None
        cfg = {"server": self.server}
        if self.username:
            cfg["username"] = self.username
        if self.password:
            cfg["password"] = self.password
        return cfg


@dataclass
class Config:
    # Hedef
    url: str | None = None              # Google Maps işletme URL'i
    search: str | None = None           # veya işletme adı ile arama

    # Toplama
    max_reviews: int = 0                # 0 = tüm yorumlar
    sort: str = "newest"                # newest | relevant | highest | lowest
    all_sorts: bool = False             # True: 4 sıralamayı da gez (Google sınırını aşmak için)
    lang: str = "en"                    # hl parametresi (tarih ayrıştırma için 'en' önerilir)

    # Tarayıcı
    headless: bool = True
    scroll_pause: float = 1.2           # her kaydırma sonrası bekleme (sn)
    max_stale_rounds: int = 6           # yeni yorum gelmeyen ard arda tur sayısı -> dur
    timeout: int = 45000               # sayfa yükleme timeout (ms)

    # Proxy
    proxy: ProxyConfig = field(default_factory=ProxyConfig)

    # Depolama / çıktı
    db_path: str = "reviews.db"
    output: str | None = None           # çıktı dosyası temel adı (uzantısız)
    export_format: str = "xlsx"         # xlsx | csv | both
    verbose: bool = True

    @classmethod
    def from_args(cls, argv: list[str] | None = None) -> "Config":
        parser = _build_parser()
        args = parser.parse_args(argv)

        # 1) Varsayılanlarla başla
        cfg = cls()

        # 2) YAML dosyası varsa üzerine yaz
        if args.config:
            cfg._merge_yaml(args.config)

        # 3) CLI argümanları (yalnızca kullanıcı verdiyse) üzerine yaz
        cfg._merge_args(args)
        return cfg

    # ---- iç yardımcılar ----
    def _merge_yaml(self, path: str) -> None:
        if yaml is None:
            raise RuntimeError("YAML config için PyYAML kurulu olmalı: pip install PyYAML")
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        proxy_data = data.pop("proxy", None) or {}
        for k, v in data.items():
            if hasattr(self, k):
                setattr(self, k, v)
        for k, v in proxy_data.items():
            if hasattr(self.proxy, k):
                setattr(self.proxy, k, v)

    def _merge_args(self, args: argparse.Namespace) -> None:
        mapping = {
            "url": args.url,
            "search": args.search,
            "max_reviews": args.max,
            "sort": args.sort,
            "lang": args.lang,
            "db_path": args.db,
            "output": args.output,
            "export_format": args.format,
        }
        for key, val in mapping.items():
            if val is not None:
                setattr(self, key, val)

        # headless: --no-headless verilirse False
        if args.no_headless:
            self.headless = False

        if args.verbose:
            self.verbose = True

        if args.all_sorts:
            self.all_sorts = True

        # proxy string -> ProxyConfig
        if args.proxy:
            self.proxy.server = args.proxy
        if args.proxy_user:
            self.proxy.username = args.proxy_user
        if args.proxy_pass:
            self.proxy.password = args.proxy_pass

    def as_dict(self) -> dict:
        d = asdict(self)
        # Parolayı loglara sızdırma
        if d.get("proxy", {}).get("password"):
            d["proxy"]["password"] = "***"
        return d


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="gmaps-yorum",
        description="Google Maps işletme yorumlarını toplayıp Excel/CSV'ye aktarır.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    src = p.add_argument_group("Hedef (biri zorunlu)")
    src.add_argument("url", nargs="?", help="Google Maps işletme URL'i")
    src.add_argument("--url", dest="url", help="Google Maps işletme URL'i (alternatif)")
    src.add_argument("--search", help="İşletme adıyla ara (URL yerine)")

    col = p.add_argument_group("Toplama")
    col.add_argument("--max", type=int, help="Maks. yorum sayısı (0 = hepsi)")
    col.add_argument("--sort", choices=["newest", "relevant", "highest", "lowest"],
                     help="Sıralama")
    col.add_argument("--all-sorts", action="store_true",
                     help="4 sıralamayı da gez ve birleştir (Google'ın tek-sıralama "
                          "sınırını aşıp DAHA FAZLA yorum toplar; daha yavaştır)")
    col.add_argument("--lang", help="Dil kodu (hl). Tarih için 'en' önerilir")

    out = p.add_argument_group("Çıktı")
    out.add_argument("--db", help="SQLite veritabanı yolu")
    out.add_argument("-o", "--output", help="Çıktı dosyası temel adı (uzantısız)")
    out.add_argument("--format", choices=["xlsx", "csv", "both"], help="Çıktı biçimi")

    br = p.add_argument_group("Tarayıcı & Proxy")
    br.add_argument("--no-headless", action="store_true",
                    help="Tarayıcıyı görünür çalıştır (hata ayıklama)")
    br.add_argument("--proxy", help="Proxy sunucu (örn http://ip:port veya socks5://ip:port)")
    br.add_argument("--proxy-user", help="Proxy kullanıcı adı")
    br.add_argument("--proxy-pass", help="Proxy parolası")

    p.add_argument("--config", help="YAML yapılandırma dosyası")
    p.add_argument("-v", "--verbose", action="store_true", help="Ayrıntılı log")
    return p

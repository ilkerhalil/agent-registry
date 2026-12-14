"""Web arayüzü: tek sayfa, derleme adımı yok.

`web/` altındaki üç dosya (index.html, app.js, style.css) paketle birlikte dağıtılır ve `/ui`
altında statik olarak servis edilir. Sayfa veriyi sunucudan gömmez; tarayıcı kendi API anahtarıyla
aynı kaynaktaki uçları çağırır.
"""

from pathlib import Path

WEB_DIR = Path(__file__).resolve().parent
INDEX = WEB_DIR / "index.html"


def index_html() -> str:
    return INDEX.read_text(encoding="utf-8")

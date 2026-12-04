"""Geriye uyumluluk: bu modül artık `docket.manifest` içinde.

Sunucu paketi istemci kodunu tekrar etmez; burada kalan tek şey import yolunu
korumak. Yeni kod doğrudan `docket` kullanmalı.
"""

from docket.manifest import *  # noqa: F401,F403

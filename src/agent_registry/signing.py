"""Geriye uyumluluk: bu modül artık `docket.signing` içinde.

Sunucu paketi istemci kodunu tekrar etmez; burada kalan tek şey import yolunu
korumak. Yeni kod doğrudan `docket` kullanmalı.
"""

from docket.signing import *  # noqa: F401,F403

"""Geriye uyumluluk: bu modül artık `docket.grants` içinde.

Sunucu paketi istemci kodunu tekrar etmez; burada kalan tek şey import yolunu
korumak. Yeni kod doğrudan `docket` kullanmalı.
"""

from docket.grants import *  # noqa: F401,F403

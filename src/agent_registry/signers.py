"""Geriye uyumluluk: bu modül artık `docket.signers` içinde.

Sunucu paketi istemci kodunu tekrar etmez; burada kalan tek şey import yolunu
korumak. Yeni kod doğrudan `docket` kullanmalı.
"""

from docket.signers import *  # noqa: F401,F403

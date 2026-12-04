"""Geriye uyumluluk: bu modül artık `docket.eval_result` içinde.

Sunucu paketi istemci kodunu tekrar etmez; burada kalan tek şey import yolunu
korumak. Yeni kod doğrudan `docket` kullanmalı.
"""

from docket.eval_result import *  # noqa: F401,F403

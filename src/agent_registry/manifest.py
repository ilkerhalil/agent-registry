"""Geriye uyumluluk: bu modül artık `agent_registry_sdk.manifest` içinde.

Sunucu paketi istemci kodunu tekrar etmez; burada kalan tek şey import yolunu
korumak. Yeni kod doğrudan `agent_registry_sdk` kullanmalı.
"""

from agent_registry_sdk.manifest import *  # noqa: F401,F403

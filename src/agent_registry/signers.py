"""Geriye uyumluluk: bu modül artık `docket.signers` içinde.

Sunucu paketi istemci kodunu tekrar etmez; burada kalan tek şey import yolunu
korumak. Yeni kod doğrudan `docket` kullanmalı.
"""

from docket.signers import *  # noqa: F401,F403
from docket.signers import HmacSigner, get_signer


def get_eval_signer(settings):
    """Eval evidence verifier: dedicated HMAC key when configured, else the manifest signer."""
    key = getattr(settings, "eval_signing_key", "")
    if key:
        kid = getattr(settings, "eval_signing_key_id", "eval")
        return HmacSigner(key, kid=kid, verify_keys={kid: key})
    return get_signer(settings)

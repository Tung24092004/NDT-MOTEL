"""Local development configuration."""

import os
import re

from .settings import *

DEBUG = True

ALLOWED_HOSTS = [
    "localhost",
    "127.0.0.1",
    "[::1]",
]

_public_host = os.environ.get("NDT_PUBLIC_HOST", "").strip().lower()
if _public_host:
    if not re.fullmatch(r"[a-z0-9-]+\.trycloudflare\.com", _public_host):
        raise ValueError("NDT_PUBLIC_HOST must be an exact trycloudflare hostname.")
    ALLOWED_HOSTS.append(_public_host)

SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
SECURE_SSL_REDIRECT = False

PAYMENT_DEMO_MODE = False
PAYMENT_THOUSAND_MODE = False

"""Production configuration. Required values fail closed."""

import os as _production_os

from django.core.exceptions import ImproperlyConfigured
from .settings import *


def _required_env(name):
    value = _production_os.environ.get(name, "").strip()

    if not value:
        raise ImproperlyConfigured(
            f"Required production environment variable: {name}"
        )

    return value


DEBUG = False

SECRET_KEY = _required_env("NDT_PRODUCTION_SECRET_KEY")

if SECRET_KEY == _production_os.environ.get("NDT_SECRET_KEY"):
    raise ImproperlyConfigured(
        "Production must use a separate SECRET_KEY."
    )

ALLOWED_HOSTS = [
    value.strip()
    for value in _required_env("NDT_ALLOWED_HOSTS").split(",")
    if value.strip()
]

if not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS:
    raise ImproperlyConfigured(
        "Explicit production hosts are required."
    )

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": _required_env("NDT_PRODUCTION_DB_NAME"),
        "USER": _required_env("NDT_PRODUCTION_DB_USER"),
        "PASSWORD": _required_env("NDT_PRODUCTION_DB_PASSWORD"),
        "HOST": _required_env("NDT_PRODUCTION_DB_HOST"),
        "PORT": _required_env("NDT_PRODUCTION_DB_PORT"),
        "OPTIONS": {
            "init_command": "SET sql_mode='STRICT_TRANS_TABLES'",
        },
    }
}

if DATABASES["default"]["USER"].lower() == "root":
    raise ImproperlyConfigured(
        "Production must not use the database root account."
    )

from pathlib import Path as _StoragePath


def _production_storage_path(name):
    path = _StoragePath(_required_env(name))

    if not path.is_absolute():
        raise ImproperlyConfigured(
            f"{name} must be an absolute path."
        )

    return path.resolve()


STATIC_ROOT = _production_storage_path("NDT_STATIC_ROOT")
MEDIA_ROOT = _production_storage_path("NDT_MEDIA_ROOT")

_PRIVATE_ROOT = _production_storage_path("NDT_PRIVATE_ROOT")

PRIVATE_PAYMENT_EVIDENCE_ROOT = (
    _PRIVATE_ROOT / "payment_evidence"
)

PRIVATE_PAYMENT_DEMO_EVIDENCE_ROOT = (
    _PRIVATE_ROOT / "payment_demo_evidence"
)

PRIVATE_COTENANT_IDENTITY_EVIDENCE_ROOT = (
    _PRIVATE_ROOT / "cotenant_identity_evidence"
)

PRIVATE_BOOKING_DISCOUNT_EVIDENCE_ROOT = (
    _PRIVATE_ROOT / "booking_discount_evidence"
)

PRIVATE_CCCD_ROOT = _PRIVATE_ROOT / "cccd"


def _paths_overlap(first, second):
    return (
        first == second
        or first in second.parents
        or second in first.parents
    )


_storage_roots = [
    STATIC_ROOT,
    MEDIA_ROOT,
    _PRIVATE_ROOT,
]

for index, first in enumerate(_storage_roots):
    for second in _storage_roots[index + 1:]:
        if _paths_overlap(first, second):
            raise ImproperlyConfigured(
                "Static, media and private storage must be separated."
            )

for target in _storage_roots:
    for source in STATICFILES_DIRS:
        if _paths_overlap(
            target, _StoragePath(source).resolve()
        ):
            raise ImproperlyConfigured(
                "Storage overlaps a static source directory."
            )

    if target == BASE_DIR.resolve() or target in BASE_DIR.resolve().parents:
        raise ImproperlyConfigured(
            "Storage cannot contain the project source."
        )


SESSION_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True

CSRF_COOKIE_SECURE = True

SECURE_SSL_REDIRECT = True
SECURE_CONTENT_TYPE_NOSNIFF = True

X_FRAME_OPTIONS = "DENY"

PAYMENT_DEMO_MODE = False
PAYMENT_THOUSAND_MODE = False


# Prevent accidental use of local or test database identities.
_FORBIDDEN_DATABASE_NAMES = {
    "ndt_motel_candidate",
    "ndt_motel_sandbox",
    "test_ndt_motel",
    "test_ndt_motel_history_0020",
    "test_ndt_motel_history_0027",
    "ndt_phase4_acceptance",
}

_FORBIDDEN_DATABASE_USERS = {
    "root",
    "ndt_candidate",
    "ndt_sandbox",
    "ndt_motel_test",
    "ndt_history_test",
    "ndt_phase4_test",
}

if DATABASES["default"]["NAME"].lower() in _FORBIDDEN_DATABASE_NAMES:
    raise ImproperlyConfigured(
        "Production cannot use a development or test database."
    )

if DATABASES["default"]["USER"].lower() in _FORBIDDEN_DATABASE_USERS:
    raise ImproperlyConfigured(
        "Production cannot use a development or test account."
    )

try:
    _database_port = int(DATABASES["default"]["PORT"])
except ValueError:
    raise ImproperlyConfigured("Invalid production database port.")

if not 1 <= _database_port <= 65535:
    raise ImproperlyConfigured("Invalid production database port.")


# Production HTTP and security configuration.
from urllib.parse import urlsplit as _urlsplit


def _security_bool(name, default=False):
    value = _production_os.environ.get(
        name, "true" if default else "false"
    ).strip().lower()

    if value not in {"true", "false"}:
        raise ImproperlyConfigured(
            f"{name} must be true or false."
        )

    return value == "true"


for _host in ALLOWED_HOSTS:
    if (
        "*" in _host
        or "/" in _host
        or ":" in _host
        or _host.startswith(".")
        or any(c.isspace() for c in _host)
    ):
        raise ImproperlyConfigured(
            "Explicit production hostnames are required."
        )


CSRF_TRUSTED_ORIGINS = [
    value.strip()
    for value in _required_env(
        "NDT_CSRF_TRUSTED_ORIGINS"
    ).split(",")
    if value.strip()
]

if not CSRF_TRUSTED_ORIGINS:
    raise ImproperlyConfigured(
        "At least one trusted HTTPS origin is required."
    )

for _origin in CSRF_TRUSTED_ORIGINS:
    _parsed = _urlsplit(_origin)

    if (
        _parsed.scheme != "https"
        or _parsed.hostname not in ALLOWED_HOSTS
        or _parsed.path
        or _parsed.query
        or _parsed.fragment
        or _parsed.username
        or _parsed.password
        or "*" in _origin
    ):
        raise ImproperlyConfigured(
            "Invalid trusted production HTTPS origin."
        )


SESSION_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"

CSRF_COOKIE_SECURE = True
CSRF_COOKIE_SAMESITE = "Lax"

SECURE_SSL_REDIRECT = True
SECURE_CONTENT_TYPE_NOSNIFF = True

SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"

USE_X_FORWARDED_HOST = False
USE_X_FORWARDED_PORT = False

SECURE_PROXY_SSL_HEADER = (
    ("HTTP_X_FORWARDED_PROTO", "https")
    if _security_bool("NDT_TRUSTED_HTTPS_PROXY")
    else None
)

try:
    SECURE_HSTS_SECONDS = int(
        _production_os.environ.get(
            "NDT_HSTS_SECONDS", "300"
        )
    )
except ValueError:
    raise ImproperlyConfigured(
        "NDT_HSTS_SECONDS must be an integer."
    )

if not 0 <= SECURE_HSTS_SECONDS <= 31536000:
    raise ImproperlyConfigured(
        "Invalid HSTS duration."
    )

SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False


# Production logging.
_LOG_LEVEL = _production_os.environ.get(
    "NDT_LOG_LEVEL", "INFO"
).strip().upper()

if _LOG_LEVEL not in {
    "INFO", "WARNING", "ERROR", "CRITICAL"
}:
    raise ImproperlyConfigured(
        "Invalid production log level."
    )

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,

    "formatters": {
        "standard": {
            "format": (
                "{asctime} | {levelname} | "
                "{name} | {message}"
            ),
            "style": "{",
        },
    },

    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "standard",
            "stream": "ext://sys.stderr",
        },
        "discard": {
            "class": "logging.NullHandler",
        },
    },

    "root": {
        "handlers": ["console"],
        "level": _LOG_LEVEL,
    },

    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },

        "django.request": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },

        "django.security": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },

        "django.db.backends": {
            "handlers": ["discard"],
            "level": "CRITICAL",
            "propagate": False,
        },

        "core": {
            "handlers": ["console"],
            "level": _LOG_LEVEL,
            "propagate": False,
        },

        "ndt.payment": {
            "handlers": ["console"],
            "level": _LOG_LEVEL,
            "propagate": False,
        },

        "ndt.payos": {
            "handlers": ["console"],
            "level": _LOG_LEVEL,
            "propagate": False,
        },
    },
}

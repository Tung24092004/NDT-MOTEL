"""Opt-in MariaDB settings for the existing, isolated test database."""

import os

from django.core.exceptions import ImproperlyConfigured

from .settings import *  # noqa: F403


_test_password = os.environ.get("NDT_TEST_DB_PASSWORD")
if not _test_password:
    raise ImproperlyConfigured("NDT_TEST_DB_PASSWORD is required for isolated tests.")

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": "test_ndt_motel",
        "USER": "ndt_motel_test",
        "PASSWORD": _test_password,
        "HOST": "localhost",
        "PORT": "3307",
        "OPTIONS": {"init_command": "SET sql_mode='STRICT_TRANS_TABLES'"},
        "TEST": {"NAME": "test_ndt_motel", "MIRROR": None},
    },
}
DATABASE_ROUTERS = []
TEST_RUNNER = "motel_management.trinh_chay_test_cach_ly.ExistingDatabaseTestRunner"


from pathlib import Path

ISOLATED_ROOT = Path(BASE_DIR) / ".plan01-approved-storage"

MEDIA_ROOT = ISOLATED_ROOT / "media"

for key in list(globals()):
    if key.startswith("PRIVATE_") and key.endswith("_ROOT"):
        globals()[key] = ISOLATED_ROOT / key.lower()

EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

PAYMENT_DEMO_MODE = False
PAYMENT_THOUSAND_MODE = False

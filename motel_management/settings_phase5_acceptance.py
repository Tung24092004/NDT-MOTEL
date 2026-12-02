"""Opt-in settings for the dedicated Phase 5 financial acceptance schema."""

import os

from django.core.exceptions import ImproperlyConfigured

from .settings import *  # noqa: F403


_acceptance_password = os.environ.get("NDT_PHASE5_ACCEPTANCE_DB_PASSWORD")
if not _acceptance_password:
    raise ImproperlyConfigured(
        "NDT_PHASE5_ACCEPTANCE_DB_PASSWORD is required for Phase 5 acceptance."
    )

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": "ndt_phase4_acceptance",
        "USER": "ndt_phase4_test",
        "PASSWORD": _acceptance_password,
        "HOST": "localhost",
        "PORT": "3307",
        "OPTIONS": {"init_command": "SET sql_mode='STRICT_TRANS_TABLES'"},
        "TEST": {"NAME": "ndt_phase4_acceptance", "MIRROR": None},
    },
}
DATABASE_ROUTERS = []
TEST_RUNNER = (
    "motel_management.trinh_chay_test_tai_chinh_cach_ly."
    "Phase5FinancialAcceptanceRunner"
)


from pathlib import Path

ISOLATED_ROOT = Path(BASE_DIR) / ".financial-test-storage"
MEDIA_ROOT = ISOLATED_ROOT / "media"

for key in list(globals()):
    if key.startswith("PRIVATE_") and key.endswith("_ROOT"):
        globals()[key] = ISOLATED_ROOT / key.lower()

EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

PAYMENT_DEMO_MODE = False
PAYMENT_THOUSAND_MODE = False

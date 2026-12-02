from .settings import *  # noqa: F403,F401

P6C_BACKUP = BASE_DIR / "luu_tru" / "ban_sao_luu" / "contract_management_p6c_20261005_before"  # noqa: F405
TEMPLATES[0]["DIRS"] = [P6C_BACKUP / "templates", *TEMPLATES[0]["DIRS"]]  # noqa: F405
STATICFILES_DIRS = [P6C_BACKUP / "static", BASE_DIR / "static"]  # noqa: F405

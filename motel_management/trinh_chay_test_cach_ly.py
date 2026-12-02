"""Guard Django's normal test pipeline and reuse only test_ndt_motel.

Explicit vault-backed invocation (never prints the password)::

    python -B -m motel_management.trinh_chay_test_cach_ly LABEL --keepdb --parallel=1
"""

import os
import sys
from contextlib import ExitStack
from unittest.mock import patch

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import connections, router

from .trinh_chay_test import CleanTestRunner


DATABASE_NAME = "test_ndt_motel"
DATABASE_USER = "ndt_motel_test"
CREDENTIAL_TARGET = "NDT_MOTEL/test_ndt_motel/ndt_motel_test"
PASSWORD_ENVIRONMENT = "NDT_TEST_DB_PASSWORD"
_PRIVILEGES = {"SELECT", "INSERT", "UPDATE", "DELETE", "CREATE", "ALTER", "INDEX", "DROP"}
_OPTIONS = {"init_command": "SET sql_mode='STRICT_TRANS_TABLES'"}


class ExistingDatabaseTestRunner(CleanTestRunner):
    """Keep Django migrations/serialization, but forbid database lifecycle SQL."""

    _guard_connection = None
    _original_destroy_test_db = None

    def _validate_configuration(self):
        if self.keepdb is not True or type(self.parallel) is not int or self.parallel != 1:
            raise ImproperlyConfigured("Isolated tests require --keepdb --parallel=1.")
        if list(settings.DATABASES) != ["default"] or list(connections) != ["default"]:
            raise ImproperlyConfigured("Isolated tests permit only the default alias.")
        if settings.DATABASE_ROUTERS or router.routers:
            raise ImproperlyConfigured("Database routers are forbidden for isolated tests.")
        password = os.environ.get(PASSWORD_ENVIRONMENT)
        if not password:
            raise ImproperlyConfigured("NDT_TEST_DB_PASSWORD is required for isolated tests.")
        connection = connections["default"]
        expected = {
            "ENGINE": "django.db.backends.mysql",
            "NAME": DATABASE_NAME,
            "USER": DATABASE_USER,
            "HOST": "localhost",
            "PORT": "3307",
        }
        for configuration in (settings.DATABASES["default"], connection.settings_dict):
            if any(configuration.get(key) != value for key, value in expected.items()):
                raise ImproperlyConfigured("Unexpected isolated database configuration.")
            test = configuration.get("TEST") or {}
            if test.get("NAME") != DATABASE_NAME or test.get("MIRROR") not in (None, ""):
                raise ImproperlyConfigured("Test database names and mirrors are restricted.")
            if configuration.get("OPTIONS") != _OPTIONS:
                raise ImproperlyConfigured("Unexpected database connection options.")
            if configuration.get("PASSWORD") != password:
                raise ImproperlyConfigured("Test credentials must come from NDT_TEST_DB_PASSWORD.")
        return connection

    def _verify_connection(self):
        connection = self._validate_configuration()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT DATABASE(), CURRENT_USER()")
                identity = cursor.fetchone()
                cursor.execute("SHOW GRANTS")
                grants = [row[0] for row in cursor.fetchall()]
        except Exception:
            raise ImproperlyConfigured("Isolated MariaDB authentication failed.") from None
        if identity != (DATABASE_NAME, DATABASE_USER + "@localhost"):
            raise ImproperlyConfigured("Unexpected MariaDB database or authenticated account.")
        schema_grant = False
        for grant in grants:
            prefix = grant.split(" TO ", 1)[0]
            if "WITH GRANT OPTION" in grant:
                raise ImproperlyConfigured("Test credentials must not delegate privileges.")
            if prefix == "GRANT USAGE ON *.*":
                continue  # USAGE grants no global privileges.
            if not prefix.startswith("GRANT ") or " ON " not in prefix:
                raise ImproperlyConfigured("Unexpected test account privileges or roles.")
            privileges, scope = prefix[6:].split(" ON ", 1)
            if scope != r"`test\_ndt\_motel`.*" or set(privileges.split(", ")) != _PRIVILEGES:
                raise ImproperlyConfigured("Test privileges must cover only the exact test schema.")
            schema_grant = True
        if not schema_grant:
            raise ImproperlyConfigured("Required test schema privileges are missing.")
        return connection

    def _require_guard(self):
        connection = self._validate_configuration()
        if self._guard_connection is not connection:
            raise ImproperlyConfigured("Database setup requires the active isolation guard.")
        return connection

    @staticmethod
    def _deny_database_lifecycle(*args, **kwargs):
        raise ImproperlyConfigured("Creating, deleting, or cloning databases is forbidden.")

    def _reuse_existing_database(self, verbosity, autoclobber, keepdb=False):
        self._require_guard()
        if keepdb is not True:
            raise ImproperlyConfigured("The existing test database must be preserved.")
        self._verify_connection()
        return DATABASE_NAME

    def _preserve_database(self, old_database_name=None, verbosity=1, keepdb=False, suffix=None):
        self._require_guard()
        if keepdb is not True or suffix is not None or old_database_name not in (None, DATABASE_NAME):
            self._deny_database_lifecycle()
        self._verify_connection()
        return self._original_destroy_test_db(
            old_database_name=old_database_name,
            verbosity=verbosity,
            keepdb=True,
            suffix=None,
        )

    def run_tests(self, test_labels, **kwargs):
        connection = self._verify_connection()  # Before CleanTestRunner creates media files.
        if self._guard_connection is not None:
            raise ImproperlyConfigured("Nested isolated test runs are forbidden.")
        creation = connection.creation
        self._original_destroy_test_db = creation.destroy_test_db
        self._guard_connection = connection
        try:
            with ExitStack() as guards:
                guards.enter_context(patch.object(creation, "_create_test_db", self._reuse_existing_database))
                guards.enter_context(patch.object(creation, "destroy_test_db", self._preserve_database))
                for name in ("_execute_create_test_db", "_destroy_test_db", "clone_test_db", "_clone_test_db"):
                    guards.enter_context(patch.object(creation, name, self._deny_database_lifecycle))
                return super().run_tests(test_labels, **kwargs)
        finally:
            self._guard_connection = None
            self._original_destroy_test_db = None

    def setup_databases(self, **kwargs):
        self._require_guard()
        self._verify_connection()
        return super().setup_databases(**kwargs)

    def teardown_databases(self, old_config, **kwargs):
        self._require_guard()
        self._verify_connection()
        return super().teardown_databases(old_config, **kwargs)


def _password_from_vault():
    """Read the approved current-user generic credential without printing it."""
    if sys.platform != "win32":
        raise ImproperlyConfigured("The test credential requires Windows Credential Manager.")
    import ctypes
    from ctypes import wintypes

    class Credential(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
            ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
            ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
            ("CredentialBlob", ctypes.POINTER(wintypes.BYTE)), ("Persist", wintypes.DWORD),
            ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
            ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR),
        ]

    api = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
    api.CredReadW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
        ctypes.POINTER(ctypes.POINTER(Credential)),
    ]
    api.CredReadW.restype = wintypes.BOOL
    api.CredFree.argtypes = [ctypes.c_void_p]
    api.CredFree.restype = None
    credential = ctypes.POINTER(Credential)()
    if not api.CredReadW(CREDENTIAL_TARGET, 1, 0, ctypes.byref(credential)):
        raise ImproperlyConfigured("The approved Windows test credential is unavailable.")
    try:
        stored = credential.contents
        if stored.UserName != DATABASE_USER or not 0 < stored.CredentialBlobSize <= 512:
            raise ImproperlyConfigured("Unexpected Windows test credential metadata.")
        try:
            return ctypes.string_at(stored.CredentialBlob, stored.CredentialBlobSize).decode("utf-16-le")
        except UnicodeError:
            raise ImproperlyConfigured("The Windows test credential is invalid.") from None
    finally:
        api.CredFree(credential)


def main():
    """Explicitly load the vault secret, then delegate to Django's test command."""
    if settings.configured:
        raise ImproperlyConfigured("The vault launcher requires a fresh Python process.")
    arguments = sys.argv[1:]
    for argument in arguments:
        option = argument.split("=", 1)[0]
        # Django's argparse parser accepts abbreviated long options, too.
        if len(option) > 2 and option.startswith("--") and any(
            forbidden.startswith(option) for forbidden in ("--settings", "--testrunner")
        ):
            raise ImproperlyConfigured("The vault launcher fixes the isolated settings and runner.")
    os.environ[PASSWORD_ENVIRONMENT] = _password_from_vault()
    os.environ["DJANGO_SETTINGS_MODULE"] = "motel_management.settings_test"
    from django.core.management import execute_from_command_line

    execute_from_command_line(["manage.py", "test", *arguments])


if __name__ == "__main__":
    main()

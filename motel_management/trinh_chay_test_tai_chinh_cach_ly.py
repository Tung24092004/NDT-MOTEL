"""Fail-closed launcher for the three Phase 5 financial regression modules.

This module never provisions credentials or schemas.  A DBA must provision the
dedicated account and exact grants before the launcher can pass its preflight.
"""

import os
import sys
from contextlib import ExitStack
from unittest.mock import patch

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import connections, router

from .trinh_chay_test import CleanTestRunner


DATABASE_NAME = "ndt_phase4_acceptance"
DATABASE_USER = "ndt_phase4_test"
CREDENTIAL_TARGET = (
    "NDT_MOTEL/ndt_phase4_acceptance/ndt_phase4_test"
)
PASSWORD_ENVIRONMENT = "NDT_PHASE5_ACCEPTANCE_DB_PASSWORD"
ALLOWED_LABELS = {
    "core.tests.test_financial_integrity_hardening",
    "core.tests.test_invoice_receipt_lifecycle",
    "core.tests.test_deposit_settlement",
}
TRANSACTION_TEST_CLASSES = {
    "core.tests.test_financial_integrity_hardening."
    "OutboundRefundClaimConcurrencyTests",
    "core.tests.test_deposit_settlement.DepositSettlementConcurrencyTests",
}
EXPECTED_PRIVILEGES = {
    "SELECT", "INSERT", "UPDATE", "DELETE", "CREATE", "DROP", "ALTER", "INDEX",
}
EXPECTED_OPTIONS = {"init_command": "SET sql_mode='STRICT_TRANS_TABLES'"}


def _copy_django_context_for_python314(context):
    """Compatibility for Django 4.2's copy(super()) on CPython 3.14."""
    duplicate = context.__class__.__new__(context.__class__)
    duplicate.__dict__ = context.__dict__.copy()
    duplicate.dicts = context.dicts[:]
    return duplicate


class Phase5FinancialAcceptanceRunner(CleanTestRunner):
    """Reuse one verified schema while denying database lifecycle operations."""

    _guard_connection = None
    _original_destroy_test_db = None

    def _validate_configuration(self):
        if self.keepdb is not True or type(self.parallel) is not int or self.parallel != 1:
            raise ImproperlyConfigured(
                "Phase 5 acceptance requires --keepdb --parallel=1."
            )
        if list(settings.DATABASES) != ["default"] or list(connections) != ["default"]:
            raise ImproperlyConfigured("Only the default database alias is permitted.")
        if settings.DATABASE_ROUTERS or router.routers:
            raise ImproperlyConfigured("Database routers are forbidden.")
        password = os.environ.get(PASSWORD_ENVIRONMENT)
        if not password:
            raise ImproperlyConfigured("The Phase 5 acceptance credential is unavailable.")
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
                raise ImproperlyConfigured("Unexpected acceptance database configuration.")
            test = configuration.get("TEST") or {}
            if test.get("NAME") != DATABASE_NAME or test.get("MIRROR") not in (None, ""):
                raise ImproperlyConfigured("Unexpected test database name or mirror.")
            if configuration.get("OPTIONS") != EXPECTED_OPTIONS:
                raise ImproperlyConfigured("Unexpected database connection options.")
            if configuration.get("PASSWORD") != password:
                raise ImproperlyConfigured("Acceptance credentials must come from the vault.")
        return connection

    def _verify_connection_and_grants(self):
        connection = self._validate_configuration()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT DATABASE(), CURRENT_USER(), @@port")
                identity = cursor.fetchone()
                cursor.execute("SHOW GRANTS")
                grants = [row[0] for row in cursor.fetchall()]
        except Exception:
            raise ImproperlyConfigured("Acceptance database preflight failed.") from None
        if identity != (DATABASE_NAME, DATABASE_USER + "@localhost", 3307):
            raise ImproperlyConfigured("Unexpected database or authenticated account.")
        schema_grant = False
        for grant in grants:
            prefix = grant.split(" TO ", 1)[0]
            if "WITH GRANT OPTION" in grant:
                raise ImproperlyConfigured("The acceptance account may not grant privileges.")
            if prefix == "GRANT USAGE ON *.*":
                continue
            if not prefix.startswith("GRANT ") or " ON " not in prefix:
                raise ImproperlyConfigured("Unexpected account privilege or role.")
            privileges, scope = prefix[6:].split(" ON ", 1)
            if scope != r"`ndt\_phase4\_acceptance`.*":
                raise ImproperlyConfigured("Privileges escape the acceptance schema.")
            if set(privileges.split(", ")) != EXPECTED_PRIVILEGES:
                raise ImproperlyConfigured("Unexpected acceptance account privileges.")
            schema_grant = True
        if not schema_grant:
            raise ImproperlyConfigured("Required schema-scoped privileges are missing.")
        return connection

    def _require_guard(self):
        connection = self._validate_configuration()
        if self._guard_connection is not connection:
            raise ImproperlyConfigured("Database setup requires the active safety guard.")
        return connection

    @staticmethod
    def _deny_database_lifecycle(*args, **kwargs):
        raise ImproperlyConfigured(
            "Creating, deleting, cloning, or resetting databases is forbidden."
        )

    def _guard_call_command(self, original):
        def guarded(command_name, *args, **kwargs):
            name = command_name if isinstance(command_name, str) else command_name.__class__.__module__
            if name == "flush" or str(name).endswith(".flush"):
                if kwargs.get("database", "default") != "default":
                    raise ImproperlyConfigured("Flush is restricted to the default acceptance alias.")
                self._require_guard()
                self._verify_connection_and_grants()
            return original(command_name, *args, **kwargs)
        return guarded

    def _reuse_existing_database(self, verbosity, autoclobber, keepdb=False):
        self._require_guard()
        if keepdb is not True:
            self._deny_database_lifecycle()
        self._verify_connection_and_grants()
        return DATABASE_NAME

    def _preserve_database(
        self, old_database_name=None, verbosity=1, keepdb=False, suffix=None,
    ):
        self._require_guard()
        if keepdb is not True or suffix is not None or old_database_name not in (
            None, DATABASE_NAME,
        ):
            self._deny_database_lifecycle()
        self._verify_connection_and_grants()
        return self._original_destroy_test_db(
            old_database_name=old_database_name,
            verbosity=verbosity,
            keepdb=True,
            suffix=None,
        )

    def run_tests(self, test_labels, **kwargs):
        if len(test_labels) != 3 or set(test_labels) != ALLOWED_LABELS:
            raise ImproperlyConfigured("Only the three approved financial modules may run.")
        connection = self._verify_connection_and_grants()
        if self._guard_connection is not None:
            raise ImproperlyConfigured("Nested acceptance runs are forbidden.")
        creation = connection.creation
        self._original_destroy_test_db = creation.destroy_test_db
        self._guard_connection = connection
        try:
            import django.core.management
            import django.template.context
            import django.test.testcases

            core_call_command = django.core.management.call_command
            testcase_call_command = django.test.testcases.call_command
            with ExitStack() as guards:
                guards.enter_context(patch.object(creation, "_create_test_db", self._reuse_existing_database))
                guards.enter_context(patch.object(creation, "destroy_test_db", self._preserve_database))
                for name in (
                    "_execute_create_test_db", "_destroy_test_db",
                    "clone_test_db", "_clone_test_db",
                ):
                    guards.enter_context(patch.object(creation, name, self._deny_database_lifecycle))
                guards.enter_context(patch.object(
                    django.core.management,
                    "call_command",
                    self._guard_call_command(core_call_command),
                ))
                guards.enter_context(patch.object(
                    django.test.testcases,
                    "call_command",
                    self._guard_call_command(testcase_call_command),
                ))
                if sys.version_info >= (3, 14):
                    guards.enter_context(patch.object(
                        django.template.context.BaseContext,
                        "__copy__",
                        _copy_django_context_for_python314,
                    ))
                return super().run_tests(test_labels, **kwargs)
        finally:
            self._guard_connection = None
            self._original_destroy_test_db = None

    def setup_databases(self, **kwargs):
        self._require_guard()
        self._verify_connection_and_grants()
        return super().setup_databases(**kwargs)

    def teardown_databases(self, old_config, **kwargs):
        self._require_guard()
        self._verify_connection_and_grants()
        return super().teardown_databases(old_config, **kwargs)


def _password_from_vault():
    """Read the dedicated Windows generic credential without printing it."""
    if sys.platform != "win32":
        raise ImproperlyConfigured("The acceptance credential requires Windows Credential Manager.")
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
        raise ImproperlyConfigured("The approved acceptance credential is unavailable.")
    try:
        stored = credential.contents
        if stored.UserName != DATABASE_USER or not 0 < stored.CredentialBlobSize <= 512:
            raise ImproperlyConfigured("Unexpected acceptance credential metadata.")
        try:
            return ctypes.string_at(
                stored.CredentialBlob, stored.CredentialBlobSize,
            ).decode("utf-16-le")
        except UnicodeError:
            raise ImproperlyConfigured("The acceptance credential is invalid.") from None
    finally:
        api.CredFree(credential)


def main():
    if settings.configured:
        raise ImproperlyConfigured("The acceptance launcher requires a fresh process.")
    arguments = sys.argv[1:]
    for argument in arguments:
        option = argument.split("=", 1)[0]
        if len(option) > 2 and option.startswith("--") and any(
            forbidden.startswith(option)
            for forbidden in ("--settings", "--testrunner")
        ):
            raise ImproperlyConfigured("The acceptance settings and runner are fixed.")
    os.environ[PASSWORD_ENVIRONMENT] = _password_from_vault()
    os.environ["DJANGO_SETTINGS_MODULE"] = (
        "motel_management.settings_phase5_acceptance"
    )
    from django.core.management import execute_from_command_line

    execute_from_command_line(["manage.py", "test", *arguments])


if __name__ == "__main__":
    main()

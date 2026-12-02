import json

from django.core.management.base import BaseCommand
from django.db import connection

from core.dich_vu.kiem_tra_bao_ve_luu_tru_hien_tai import inspect_active_residence_guard_preflight


def _select_only(execute, sql, params, many, context):
    if not sql.lstrip().upper().startswith("SELECT "):
        raise RuntimeError("Preflight only permits SELECT queries")
    return execute(sql, params, many, context)


class Command(BaseCommand):
    help = "Read-only active-residence guard preflight."

    def handle(self, *args, **options):
        connection.ensure_connection()
        with connection.execute_wrapper(_select_only):
            report = inspect_active_residence_guard_preflight()
        self.stdout.write(json.dumps(report, ensure_ascii=True, sort_keys=True, default=str))

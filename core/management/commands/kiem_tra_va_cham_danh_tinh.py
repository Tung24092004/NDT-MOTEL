from django.core.management.base import BaseCommand
from django.db import connection

from core.dich_vu.kiem_tra_va_cham_danh_tinh import inspect_person_collisions


def _select_only(execute, sql, params, many, context):
    # Defense in depth: all SQL issued by the inspector must be a plain SELECT.
    if not sql.lstrip().upper().startswith("SELECT "):
        raise RuntimeError("Inspector only permits SELECT queries")
    return execute(sql, params, many, context)


class Command(BaseCommand):
    help = "Read-only person collision candidates; matches do not prove identity."

    def handle(self, *args, **options):
        # Django's MySQL backend initializes session settings on connection.
        # Establish it before guarding the inspection's SQL statements.
        connection.ensure_connection()
        with connection.execute_wrapper(_select_only):
            report = inspect_person_collisions()
        candidates = report["candidates"]
        self.stdout.write("READ ONLY: CCCD matches are candidates, not verified links.")
        self.stdout.write(f"Cross-model candidates: {len(candidates)}")
        for row in candidates:
            self.stdout.write(f"  CCCD {row['masked']} tenant_ids={row['tenant_ids']} identity_ids={row['identity_ids']}")
        self.stdout.write(f"Missing/invalid identifiers: {len(report['identifiers'])}")
        for kind, pk, reason in report["identifiers"]:
            self.stdout.write(f"  {kind} id={pk} {reason}")
        dual = [row for row in candidates if row["dual_face"]]
        self.stdout.write(f"Dual FaceProfile candidates: {len(dual)}")
        for row in dual:
            self.stdout.write(f"  tenant_ids={row['tenant_ids']} identity_ids={row['identity_ids']}")
        conflicts = [row for row in candidates if row["principal"] and row["cotenant"]]
        self.stdout.write(f"Cross-role active residency candidates: {len(conflicts)}")
        for row in conflicts:
            self.stdout.write(f"  principal (tenant, contract, room)={row['principal']} cotenant (identity, residency, contract, room)={row['cotenant']}")
        self.stdout.write(f"Ambiguous conditions: {len(report['ambiguous'])}")
        for reason, ids in report["ambiguous"]:
            self.stdout.write(f"  {reason} ids={ids}")

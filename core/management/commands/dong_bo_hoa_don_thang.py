"""Operator/scheduler entry point. The default is a read-only preview."""
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from core.dich_vu import dong_bo_hoa_don_thang as monthly
from core.models import CoSo


class Command(BaseCommand):
    help = "Prepare monthly invoice drafts, or preview them without writes. Never publishes."

    def add_arguments(self, parser):
        parser.add_argument("--period", default=None, help="YYYY-MM; defaults to the current month")
        parser.add_argument("--facility", type=int, default=None)
        parser.add_argument("--actor-id", type=int, default=None, help="Required for --apply")
        parser.add_argument("--apply", action="store_true", help="Create/update eligible drafts; never publish")

    def handle(self, *args, **options):
        apply = options["apply"]
        actor_id = options["actor_id"]
        period = options["period"] or monthly.current_period()
        facility = options["facility"]
        if apply and actor_id is None:
            raise CommandError("--apply requires an explicit active admin --actor-id.")

        def perform():
            users = get_user_model().objects.filter(is_active=True)
            actor = (users.filter(pk=actor_id).first() if actor_id is not None else
                     (users.filter(is_superuser=True).order_by("pk").first() or
                      users.filter(is_staff=True).order_by("pk").first()))
            if actor is None:
                raise CommandError("No suitable Admin account; supply --actor-id.")
            if facility is not None and not CoSo.objects.filter(pk=facility).exists():
                raise CommandError("Invalid facility ID.")
            try:
                return monthly.run_month(actor=actor, period=period, facility_id=facility, apply=apply)
            except (PermissionDenied, ValidationError) as error:
                raise CommandError(str(error)) from error

        if apply:
            rows = perform()
        else:
            # On the project's MariaDB/MySQL database, enforce SQL-level
            # read-only access, not merely an application convention.
            if connection.vendor != "mysql" or not transaction.get_autocommit():
                raise CommandError("Read-only preview requires the project's MySQL/MariaDB autocommit connection.")
            try:
                with connection.cursor() as cursor:
                    cursor.execute("START TRANSACTION READ ONLY")
                rows = perform()
            finally:
                connection.rollback()

        self.stdout.write(f"PERIOD {period} | {'APPLY DRAFTS ONLY' if apply else 'READ ONLY'}")
        for row in rows:
            self.stdout.write(f"{row.status.upper():8} {row.contract_number} | {row.facility} / {row.room} | invoice={row.invoice_id} | raw_total={row.amount} | {row.reason}")
        summary = ", ".join(f"{status}={sum(r.status == status for r in rows)}" for status in ("ready", "missing", "stale", "created", "updated", "issued", "blocked"))
        self.stdout.write(summary)
        self.stdout.write(self.style.SUCCESS("No invoices published; no payment or deposit records modified."))

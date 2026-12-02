"""One-time, guarded conversion of room configuration prices."""
from decimal import Decimal, ROUND_HALF_UP

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from core.models import NhatKyThaoTac, Phong


MARKER = "MONEY_SCALE_ROOM_CONFIG_V1"
LOCK_NAME = "ndt_motel_money_scale_room_config_v1"
FIELDS = (
    "gia_thue",
    "tien_dien_moi_so",
    "tien_nuoc_moi_khoi",
    "phi_dich_vu",
    "tien_coc_mac_dinh",
)


def scaled_amount(value):
    """Scale one non-negative VND configuration value using the approved rule."""
    value = Decimal(value)
    if value < 0:
        raise CommandError("Giá cấu hình không được âm.")
    if value == 0:
        return Decimal("0")
    return max(
        Decimal("1"),
        (value / Decimal("1000")).quantize(Decimal("1"), rounding=ROUND_HALF_UP),
    )


class Command(BaseCommand):
    help = "Quy đổi một lần giá cấu hình Phòng theo tỷ lệ 1/1.000."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run", action="store_true",
            help="Xác nhận chỉ kiểm tra; đây cũng là chế độ mặc định.",
        )
        parser.add_argument(
            "--apply", action="store_true",
            help="Thực hiện quy đổi. Không truyền cờ này thì chỉ dry-run.",
        )

    def _marker_exists(self):
        return NhatKyThaoTac.objects.filter(tieu_de=MARKER).exists()

    def _acquire_lock(self):
        if connection.vendor != "mysql":
            raise CommandError("Lệnh này chỉ được phép chạy trên MySQL/MariaDB.")
        with connection.cursor() as cursor:
            cursor.execute("SELECT GET_LOCK(%s, 0)", [LOCK_NAME])
            if cursor.fetchone()[0] != 1:
                raise CommandError("Đang có một tiến trình quy đổi giá phòng khác chạy.")

    def _release_lock(self):
        with connection.cursor() as cursor:
            cursor.execute("SELECT RELEASE_LOCK(%s)", [LOCK_NAME])

    def _plan(self, rooms):
        return [
            (room, {field: scaled_amount(getattr(room, field)) for field in FIELDS})
            for room in rooms
        ]

    def handle(self, *args, **options):
        apply = options["apply"]
        if apply and options["dry_run"]:
            raise CommandError("Chỉ chọn một trong --dry-run hoặc --apply.")
        self._acquire_lock()
        try:
            if self._marker_exists():
                raise CommandError(f"Đã có marker {MARKER}; từ chối quy đổi lặp.")

            if not apply:
                rooms = list(Phong.objects.order_by("pk"))
                plan = self._plan(rooms)
                changed = sum(
                    1 for room, values in plan
                    if any(values[field] != getattr(room, field) for field in FIELDS)
                )
                electricity = next(
                    (values["tien_dien_moi_so"] for room, values in plan
                     if room.tien_dien_moi_so == Decimal("3500")),
                    None,
                )
                self.stdout.write(
                    f"DRY-RUN marker={MARKER} rooms={len(plan)} changed={changed} "
                    f"electricity_3500_to={electricity}"
                )
                return

            with transaction.atomic():
                if self._marker_exists():
                    raise CommandError(f"Đã có marker {MARKER}; từ chối quy đổi lặp.")
                rooms = list(Phong.objects.select_for_update().order_by("pk"))
                plan = self._plan(rooms)
                for room, values in plan:
                    for field, value in values.items():
                        setattr(room, field, value)
                Phong.objects.bulk_update([room for room, _ in plan], FIELDS)
                NhatKyThaoTac.objects.create(
                    hanh_dong="khac",
                    module="Money scale",
                    doi_tuong="Phong",
                    tieu_de=MARKER,
                    noi_dung="Quy đổi cấu hình giá phòng theo tỷ lệ 1/1.000.",
                    du_lieu_moi={"rooms": len(plan), "fields": list(FIELDS), "rule": "ROUND_HALF_UP"},
                )
            self.stdout.write(self.style.SUCCESS(f"APPLIED marker={MARKER} rooms={len(plan)}"))
        finally:
            self._release_lock()

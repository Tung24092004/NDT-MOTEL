import getpass
import os
import socket

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from core.dich_vu.dat_phong import create_booking
from core.dich_vu.tien_coc import get_or_create_deposit
from core.models import (
    BanChupHopDong,
    BanChupNguoiOCungHopDong,
    BaoVeLuuTruHienTai,
    CoSo,
    DanhTinhNguoiOCung,
    HopDong,
    KhaiBaoNguoiOCungDatPhong,
    NguoiOCungPhong,
    NguoiThue,
    Phong,
    PhuLucHopDong,
    YeuCauGhepNguoi,
    YeuCauNguoiOCung,
)


FACILITY = "NDT MOTEL - DEMO PAYOS"
ROOM = "P-DEMO-01"
USERNAME = "demo_payos"
MARKER = "NDT_PAYOS_DEMO_V1"
LEGACY_IDENTITY = "DEMO-PAYOS-01"
# Reserved synthetic namespace; this value is never identity-verification evidence.
DEMO_ID_PREFIX = "000"


def demo_identity_for_user(user_id):
    """Return a synthetic, non-verified identifier in the demo-only namespace."""
    if type(user_id) is not int or not 1 <= user_id <= 999_999_999:
        raise CommandError("Cannot derive the reserved demo identity.")
    return f"{DEMO_ID_PREFIX}{user_id:09d}"


def _demo_identity_in_use(identity, *, tenant_id=None):
    profiles = NguoiThue.objects.filter(cccd=identity)
    if tenant_id is not None:
        profiles = profiles.exclude(pk=tenant_id)

    return (
        profiles.exists()
        or DanhTinhNguoiOCung.objects.filter(cccd=identity).exists()
        or BaoVeLuuTruHienTai.objects.filter(cccd_key=identity).exists()
        or KhaiBaoNguoiOCungDatPhong.objects.filter(cccd=identity).exists()
        or NguoiOCungPhong.objects.filter(cccd=identity).exists()
        or NguoiOCungPhong.objects.filter(identity__cccd=identity).exists()
        or BanChupHopDong.objects.filter(
            du_lieu__nguoi_thue__cccd=identity
        ).exists()
        or BanChupNguoiOCungHopDong.objects.filter(cccd=identity).exists()
        or PhuLucHopDong.objects.filter(
            du_lieu_snapshot__cccd=identity
        ).exists()
        or YeuCauGhepNguoi.objects.filter(cccd=identity).exists()
        or YeuCauNguoiOCung.objects.filter(cccd=identity).exists()
    )


def ensure_demo_identity(tenant, user):
    if (
        tenant.ghi_chu != MARKER
        or tenant.tai_khoan_id != user.pk
        or user.username != USERNAME
    ):
        raise CommandError("Existing tenant fails the demo identity marker.")

    identity = demo_identity_for_user(user.pk)
    if tenant.cccd == identity:
        return identity
    if tenant.cccd != LEGACY_IDENTITY:
        raise CommandError(
            "Existing tenant identity is not the recognized legacy demo placeholder."
        )
    if HopDong.objects.filter(dat_phong__nguoi_thue=tenant).exists():
        raise CommandError(
            "Cannot replace a demo identity after a contract has been created."
        )
    if _demo_identity_in_use(identity, tenant_id=tenant.pk):
        raise CommandError(
            "Reserved demo identity conflicts with an existing identity record."
        )

    tenant.cccd = identity
    tenant.save(update_fields=["cccd", "ngay_cap_nhat"])
    return identity


class Command(BaseCommand):
    help = "Create or validate the isolated NDT MOTEL PayOS demo data."

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Commit the demo records to the live website database.",
        )

    def handle(self, *args, **options):
        config = settings.DATABASES["default"]
        database = str(config["NAME"])

        if options["apply"]:
            if settings.SETTINGS_MODULE != "motel_management.settings":
                raise CommandError("Live apply requires motel_management.settings.")
            if database != "ndt_motel_candidate":
                raise CommandError("Live apply requires ndt_motel_candidate.")
            if str(config["PORT"]) != "3307":
                raise CommandError("Live apply requires MariaDB port 3307.")
            for port in (8000, 8765):
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                    probe.settimeout(0.25)
                    if probe.connect_ex(("127.0.0.1", port)) == 0:
                        raise CommandError(
                            "Stop website and PayOS gateway before live apply "
                            "(ports 8000 and 8765 must be closed)."
                        )
            if getattr(settings, "PAYOS_ENABLED", False):
                raise CommandError("Live apply requires PAYOS_ENABLED=false.")
            password = (
                getattr(settings, "DEMO_PAYOS_PASSWORD", None)
                or os.environ.get("DEMO_PAYOS_PASSWORD")
            )
            confirmation = (
                getattr(settings, "DEMO_PAYOS_PASSWORD_CONFIRM", None)
                or os.environ.get("DEMO_PAYOS_PASSWORD_CONFIRM")
            )
            if not password:
                password = getpass.getpass("Password for demo_payos: ")
                confirmation = getpass.getpass("Repeat password: ")
            if not password or password != confirmation:
                raise CommandError("Password confirmation failed.")
        else:
            if settings.SETTINGS_MODULE != "motel_management.settings_phase5_acceptance":
                raise CommandError("Dry run requires the Phase 5 acceptance settings.")
            if database != "ndt_phase4_acceptance":
                raise CommandError("Dry run requires ndt_phase4_acceptance.")
            password = None

        with transaction.atomic():
            if options["apply"]:
                identifiers = self.seed(password)
            else:
                identifiers = self.seed(password)
                second = self.seed(password)
                if identifiers != second:
                    raise CommandError("Demo seed is not idempotent.")
                transaction.set_rollback(True)

        self.stdout.write(self.style.SUCCESS(
            "PAYOS DEMO DATA: " + ("APPLIED" if options["apply"] else "DRY-RUN PASS")
        ))
        self.stdout.write("Facility: " + FACILITY)
        self.stdout.write("Room: " + ROOM)
        self.stdout.write("Username: " + USERNAME)
        self.stdout.write("Booking ID: " + str(identifiers["booking"]))
        self.stdout.write("Deposit ID: " + str(identifiers["deposit"]))
        self.stdout.write("Contract: NOT CREATED")
        self.stdout.write("Invoice: NOT CREATED")

    def seed(self, password):
        facility = CoSo.objects.select_for_update().filter(ten_co_so=FACILITY).first()
        if facility is None:
            facility = CoSo.objects.create(
                ten_co_so=FACILITY,
                dia_chi="DEMO - NOT A REAL RENTAL ADDRESS",
                quan="DEMO",
                so_tang=1,
                so_phong=1,
                mo_ta=MARKER,
                trang_thai="hoat_dong",
            )
        if facility.mo_ta != MARKER or facility.trang_thai != "hoat_dong":
            raise CommandError("Existing demo facility fails isolation markers.")

        room = Phong.objects.select_for_update().filter(
            co_so=facility,
            so_phong=ROOM,
        ).first()
        if room is None:
            room = Phong.objects.create(
                co_so=facility,
                so_phong=ROOM,
                tang=1,
                loai_phong="phong_tieu_chuan",
                gia_thue=5000,
                dien_tich=20,
                so_nguoi_toi_da=1,
                tien_coc_mac_dinh=5000,
                che_do_dien="phi_co_dinh",
                phi_dien_co_dinh=2000,
                tien_dien_moi_so=0,
                tien_nuoc_moi_khoi=1000,
                phi_dich_vu=2000,
                trang_thai="trong",
                mo_ta=MARKER,
            )
        if room.mo_ta != MARKER:
            raise CommandError("Existing demo room fails isolation marker.")

        User = get_user_model()
        user = User.objects.filter(username=USERNAME).first()
        if user is None:
            user = User.objects.create_user(
                username=USERNAME,
                password=password,
                is_active=True,
                is_staff=False,
                is_superuser=False,
            )
        elif password:
            user.set_password(password)
            user.is_active = True
            user.save(update_fields=["password", "is_active"])

        tenant = NguoiThue.objects.select_for_update().filter(tai_khoan=user).first()
        if tenant is None:
            identity = demo_identity_for_user(user.pk)
            if _demo_identity_in_use(identity):
                raise CommandError(
                    "Reserved demo identity conflicts with an existing identity record."
                )
            tenant = NguoiThue.objects.create(
                tai_khoan=user,
                ho_ten="DEMO PAYOS",
                cccd=identity,
                so_dien_thoai="0000000000",
                dang_hoat_dong=True,
                trang_thai_luu_tru="da_tra_phong",
                ghi_chu=MARKER,
            )
        else:
            ensure_demo_identity(tenant, user)

        booking = self.get_booking(user, tenant, room)
        deposit = get_or_create_deposit(actor=user, booking_id=booking.pk)
        if deposit.so_tien != 5000:
            raise CommandError("Demo deposit is not 5000 VND.")

        return {
            "facility": facility.pk,
            "room": room.pk,
            "user": user.pk,
            "tenant": tenant.pk,
            "booking": booking.pk,
            "deposit": deposit.pk,
        }

    def get_booking(self, user, tenant, room):
        from core.models import DatPhong

        booking = DatPhong.objects.select_for_update().filter(
            nguoi_thue=tenant,
            phong=room,
            ghi_chu=MARKER,
        ).first()
        if booking is None:
            booking = create_booking(
                actor=user,
                room_id=room.pk,
                checkin=timezone.localdate(),
                months=3,
                people=1,
                companions=[],
                accept_terms=True,
                allow_sharing=False,
                note=MARKER,
            )
        return booking

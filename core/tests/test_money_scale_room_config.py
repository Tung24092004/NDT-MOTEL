from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError

from core.management.commands.quy_doi_gia_phong_1000 import MARKER, scaled_amount
from core.du_lieu_test.du_lieu_test_dat_phong import Phase5BookingFixture
from core.models import NhatKyThaoTac, Phong


class RoomPriceScaleCommandTests(Phase5BookingFixture):
    def setUp(self):
        super().setUp()
        self.room.gia_thue = 3000000
        self.room.tien_dien_moi_so = 3500
        self.room.tien_nuoc_moi_khoi = 15000
        self.room.phi_dich_vu = 100000
        self.room.tien_coc_mac_dinh = 3000000
        self.room.save()

    def test_rounding_rule(self):
        self.assertEqual(scaled_amount(0), 0)
        self.assertEqual(scaled_amount(1), 1)
        self.assertEqual(scaled_amount(3500), 4)
        self.assertEqual(scaled_amount(3000000), 3000)

    def test_dry_run_does_not_change_room(self):
        output = StringIO()
        call_command("quy_doi_gia_phong_1000", stdout=output)
        self.room.refresh_from_db()
        self.assertEqual(self.room.gia_thue, 3000000)
        self.assertIn("DRY-RUN", output.getvalue())
        self.assertFalse(NhatKyThaoTac.objects.filter(tieu_de=MARKER).exists())

    def test_apply_is_idempotent_and_preserves_existing_snapshots(self):
        booking, _ = self.new_booking()
        snapshot = (booking.gia_thue_thang_tai_thoi_diem_dat, booking.tien_coc_du_kien)
        call_command("quy_doi_gia_phong_1000", "--apply", stdout=StringIO())
        self.room.refresh_from_db()
        booking.refresh_from_db()
        self.assertEqual(
            (self.room.gia_thue, self.room.tien_dien_moi_so, self.room.tien_nuoc_moi_khoi,
             self.room.phi_dich_vu, self.room.tien_coc_mac_dinh),
            (3000, 4, 15, 100, 3000),
        )
        self.assertEqual(
            (booking.gia_thue_thang_tai_thoi_diem_dat, booking.tien_coc_du_kien), snapshot,
        )
        self.assertEqual(NhatKyThaoTac.objects.filter(tieu_de=MARKER).count(), 1)
        with self.assertRaises(CommandError):
            call_command("quy_doi_gia_phong_1000", "--apply", stdout=StringIO())

    def test_new_booking_uses_converted_configuration(self):
        call_command("quy_doi_gia_phong_1000", "--apply", stdout=StringIO())
        booking, _ = self.new_booking()
        self.assertEqual(booking.gia_thue_thang_tai_thoi_diem_dat, 3000)
        self.assertEqual(booking.tien_coc_du_kien, 3000)

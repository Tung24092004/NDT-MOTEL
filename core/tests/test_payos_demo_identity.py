from django.contrib.auth import get_user_model
from django.core.management.base import CommandError
from django.test import TestCase

from core.management.commands.seed_payos_demo import (
    LEGACY_IDENTITY,
    MARKER,
    USERNAME,
    _demo_identity_in_use,
    demo_identity_for_user,
    ensure_demo_identity,
)
from core.models import DanhTinhNguoiOCung, NguoiThue


class PayOSDemoIdentityTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username=USERNAME,
        )
        self.tenant = NguoiThue.objects.create(
            tai_khoan=self.user,
            ho_ten="DEMO IDENTITY TEST",
            cccd=LEGACY_IDENTITY,
            so_dien_thoai="0000000000",
            ghi_chu=MARKER,
        )

    def test_legacy_demo_placeholder_is_replaced_with_reserved_unique_id(self):
        identity = ensure_demo_identity(self.tenant, self.user)

        self.tenant.refresh_from_db()
        self.assertEqual(identity, demo_identity_for_user(self.user.pk))
        self.assertRegex(identity, r"^000[0-9]{9}$")
        self.assertEqual(self.tenant.cccd, identity)
        self.assertFalse(_demo_identity_in_use(identity, tenant_id=self.tenant.pk))

    def test_existing_identity_collision_blocks_replacement(self):
        identity = demo_identity_for_user(self.user.pk)
        DanhTinhNguoiOCung.objects.create(cccd=identity)

        with self.assertRaises(CommandError):
            ensure_demo_identity(self.tenant, self.user)

        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.cccd, LEGACY_IDENTITY)

    def test_unrecognized_tenant_identity_is_never_overwritten(self):
        self.tenant.cccd = "DEMO-OTHER-ID"
        self.tenant.save(update_fields=["cccd"])

        with self.assertRaises(CommandError):
            ensure_demo_identity(self.tenant, self.user)

        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.cccd, "DEMO-OTHER-ID")

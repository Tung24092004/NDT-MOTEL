from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from core.dich_vu.thong_bao import create_notification
from core.du_lieu_test.du_lieu_test_dat_phong import Phase5BookingFixture
from core.models import ThongBao


class CanonicalNotificationCreatorTests(Phase5BookingFixture):
    def test_tenant_creator_inbox_badge_and_poll_share_tenant_path(self):
        notice, created = create_notification(
            recipient=self.tenant,
            reference="NOTIFY-02:TENANT",
            notice_type="hop_dong",
            priority="quan_trong",
            title="Tenant canonical",
            text="Delivered through nguoi_thue.",
            url="/hop-dong-cua-toi/1/",
        )
        repeated, repeated_created = create_notification(
            recipient=self.tenant,
            reference="NOTIFY-02:TENANT",
            notice_type="hop_dong",
            priority="quan_trong",
            title="Tenant canonical",
            text="Delivered through nguoi_thue.",
            url="/hop-dong-cua-toi/1/",
        )

        self.assertTrue(created)
        self.assertFalse(repeated_created)
        self.assertEqual(notice.pk, repeated.pk)
        self.assertEqual(ThongBao.objects.filter(nguoi_thue=self.tenant).count(), 1)
        self.assertIsNone(notice.nguoi_nhan_user)

        self.client.force_login(self.user)
        response = self.client.get(reverse("thong_bao_cua_toi"))
        self.assertContains(response, notice.tieu_de)
        self.assertEqual(response.context["so_thong_bao_chua_doc"], 1)
        self.assertEqual(self.client.get(reverse("kiem_tra_thong_bao_cua_toi_moi")).json()["so_chua_doc"], 1)

    def test_admin_creator_inbox_badge_and_poll_share_user_path(self):
        notice, _ = create_notification(
            recipient=self.admin,
            reference="NOTIFY-02:ADMIN",
            title="Admin canonical",
            text="Delivered through nguoi_nhan_user.",
        )

        self.assertIsNone(notice.nguoi_thue)
        self.assertEqual(notice.nguoi_nhan_user, self.admin)
        self.client.force_login(self.admin)
        response = self.client.get(reverse("thong_bao_admin"))
        self.assertContains(response, notice.tieu_de)
        self.assertEqual(response.context["so_thong_bao_admin_chua_doc"], 1)
        self.assertEqual(self.client.get(reverse("kiem_tra_thong_bao_admin_moi")).json()["so_chua_doc"], 1)

    def test_creator_rejects_priority_outside_model_choices(self):
        with self.assertRaises(ValidationError):
            create_notification(
                recipient=self.tenant,
                title="Invalid priority",
                text="This must not be persisted.",
                priority="canh_bao",
            )
        self.assertFalse(ThongBao.objects.filter(tieu_de="Invalid priority").exists())

from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import FaceProfile, LichSuRaVao


class AdminSmartRoomOverviewTests(BusinessFixture):
    @property
    def url(self):
        return reverse('smart_room_dashboard')

    def test_authorization_and_concise_overview(self):
        self.assertRedirects(self.client.get(self.url), reverse('dang_nhap'), fetch_redirect_response=False)
        self.client.force_login(self.user)
        self.assertRedirects(self.client.get(self.url), reverse('tai_khoan'), fetch_redirect_response=False)
        self.client.force_login(self.admin)
        response = self.client.get(self.url)
        self.assertContains(response, 'Tổng quan Smart Room')
        self.assertContains(response, 'Trang quản trị')
        self.assertContains(response, 'Smart Room')
        self.assertNotContains(response, 'Ra vào &amp; Face ID')
        self.assertNotContains(response, 'Hoạt động ra vào gần đây')
        self.assertNotContains(response, 'Xem toàn bộ lịch sử')
        self.assertNotContains(response, 'Tình trạng phòng')
        self.assertNotContains(response, 'face_profile_image')

    def test_counts_use_canonical_rights_and_recent_denials(self):
        self.contract()
        self.permission()
        self.permission(hop_dong=None, nguon_cap='legacy_unknown')
        FaceProfile.objects.create(nguoi_thue=self.tenant, loai_chu_the='nguoi_thue', trang_thai='da_xac_thuc', face_encoding='[0.1]', anh_dai_dien='face_profiles/private.jpg')
        FaceProfile.objects.create(nguoi_thue=self.other, loai_chu_the='nguoi_thue', trang_thai='chua_co_anh')
        now = timezone.now()
        for when, result, source in ((now, 'tu_choi', 'camera'), (now - timedelta(days=2), 'tu_choi', 'ma_pin'), (now, 'cho_phep', 'thu_cong')):
            LichSuRaVao.objects.create(phong=self.room, nguoi_thue=self.tenant, loai_su_kien='vao', nguon=source, ket_qua=result, thoi_diem=when)
        self.client.force_login(self.admin)
        response = self.client.get(self.url)
        self.assertEqual(response.context['quyen_hieu_luc'], 1)
        self.assertEqual(response.context['face_da_xac_thuc'], 1)
        self.assertEqual(response.context['face_chua_hoan_tat'], 1)
        self.assertEqual(response.context['tu_choi_24_gio'], 1)
        self.assertNotContains(response, 'Audit Tenant')
        self.assertNotContains(response, 'face_profiles/private.jpg')
        self.assertNotContains(response, 'face_profile_image')
        for route in ('quan_ly_face_profile', 'quan_ly_quyen_ra_vao', 'smart_access_control', 'trang_xac_thuc_face_id', 'quan_ly_lich_su_ra_vao'):
            self.assertContains(response, reverse(route))
        self.assertContains(response, 'Xác thực Face ID')
        self.assertEqual(response.content.decode('utf-8').count('<article class="ndt-f5-panel admin-smart-action-card">'), 5)

    def test_admin_sidebar_links_directly_to_overview_without_a_flyout(self):
        self.client.force_login(self.admin)
        html = self.client.get(self.url).content.decode('utf-8')
        sidebar = html.split('href="/smart-room/"', 1)[1].split('</a>', 1)[0]
        self.assertIn('Smart Room', sidebar)
        self.assertNotIn('data-panel="admin-smart"', html)
        self.assertNotIn('data-panel-id="admin-smart"', html)
        self.assertNotIn('Xem lịch sử ra vào', html)
        self.assertIn('Xem lịch sử', html)
        self.assertNotIn('Xem toàn bộ lịch sử', html)
        self.client.force_login(self.user)
        response = self.client.get(reverse('quyen_va_lich_su_ra_vao_cua_toi'))
        self.assertContains(response, 'Ra vào &amp; Face ID')

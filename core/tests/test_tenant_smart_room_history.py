from datetime import timedelta

from django.contrib.auth.models import User
from django.urls import reverse
from django.utils import timezone

from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import LichSuRaVao


class TenantSmartRoomHistoryTests(BusinessFixture):
    def setUp(self):
        self.url = reverse('tenant_smart_room_history')
        self.contract_obj = self.contract()
        self.companion = self.resident(self.contract_obj)
        self.client.force_login(self.user)

    def event(self, **kwargs):
        data = dict(phong=self.room, nguoi_thue=self.tenant, loai_su_kien='vao',
                    nguon='camera', ket_qua='cho_phep', thoi_diem=timezone.now())
        data.update(kwargs)
        return LichSuRaVao.objects.create(**data)

    def test_subject_privacy_and_safe_structured_result(self):
        own = self.event(ket_qua='tu_choi', ghi_chu='SECRET score=0.987 threshold=0.363')
        self.event(nguoi_thue=self.other, ghi_chu='FOREIGN')
        self.event(nguoi_thue=None, nguoi_o_cung=self.companion, ghi_chu='COTENANT')
        self.event(nguoi_o_cung=self.companion, ghi_chu='AMBIGUOUS')
        self.event(nguoi_thue=None, ghi_chu='UNIDENTIFIED')
        for url in (self.url, reverse('quyen_va_lich_su_ra_vao_cua_toi')):
            response = self.client.get(url)
            self.assertEqual([event.pk for event in response.context['page_obj']], [own.pk])
            for secret in ('SECRET', '0.987', '0.363', 'FOREIGN', 'COTENANT', 'AMBIGUOUS', 'UNIDENTIFIED'):
                self.assertNotContains(response, secret)
            self.assertContains(response, 'Từ chối')
        self.assertContains(self.client.get(self.url), 'Face ID')

    def test_filters_pagination_and_empty_states(self):
        self.assertContains(self.client.get(self.url), 'Chưa có lịch sử ra vào')
        for index in range(22):
            self.event(thoi_diem=timezone.now() - timedelta(minutes=index))
        self.event(loai_su_kien='ra', nguon='ma_pin', ket_qua='tu_choi')
        params = {'phong': self.room.pk, 'loai': 'vao', 'nguon': 'camera',
                  'ket_qua': 'cho_phep', 'tu_ngay': self.today.isoformat(),
                  'den_ngay': self.today.isoformat()}
        response = self.client.get(self.url, params)
        self.assertEqual(response.context['page_obj'].paginator.count, 22)
        self.assertEqual(len(response.context['page_obj']), 20)
        self.assertContains(response, 'nguon=camera')
        second = self.client.get(self.url, {**params, 'page': 2})
        self.assertEqual(len(second.context['page_obj']), 2)
        self.assertContains(self.client.get(self.url, {'den_ngay': (self.today - timedelta(days=1)).isoformat()}),
                            'Không tìm thấy lượt ra vào phù hợp')

    def test_get_only_navigation_and_authentication(self):
        self.assertEqual(self.url, '/tai-khoan/smart-room/lich-su-ra-vao/')
        self.event()
        before = LichSuRaVao.objects.count(), self.effects()
        response = self.client.get(self.url)
        self.assertEqual(before, (LichSuRaVao.objects.count(), self.effects()))
        self.assertEqual(self.client.post(self.url).status_code, 405)
        self.assertContains(response, 'Các lượt ra/vào đã được hệ thống ghi nhận cho tài khoản của bạn.')
        panel = response.content.decode().split('data-panel-id="tenant-smart"', 1)[1].split('</section>', 1)[0]
        self.assertIn('Lịch sử ra vào', panel)
        self.assertIn(self.url, panel)
        self.assertNotIn(reverse('quyen_va_lich_su_ra_vao_cua_toi'), panel)
        self.client.logout()
        self.assertRedirects(self.client.get(self.url), reverse('dang_nhap'), fetch_redirect_response=False)
        self.client.force_login(self.admin)
        self.assertRedirects(self.client.get(self.url), reverse('dashboard_admin'), fetch_redirect_response=False)
        self.client.force_login(User.objects.create_user('no-tenant'))
        self.assertEqual(self.client.get(self.url).status_code, 404)

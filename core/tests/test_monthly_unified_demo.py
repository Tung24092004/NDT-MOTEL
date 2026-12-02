from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from django.core.management.base import CommandError
from django.test import RequestFactory, SimpleTestCase
from core import views_hoa_don, views_hoa_don_tu_dong
from core.management.commands.cau_hinh_dien_demo import validate_rows


class MonthlyUnifiedTests(SimpleTestCase):
    databases = set()

    def test_config_conversion_only_unclassified(self):
        rows = [dict(pk=1, che_do_dien='mo_phong_demo', tien_dien_moi_so=Decimal(4)),
                dict(pk=2, che_do_dien='chua_phan_loai', tien_dien_moi_so=Decimal(4))]
        self.assertEqual(validate_rows(rows, 2, 1), [2])
        rows[1]['che_do_dien'] = 'mo_phong_demo'
        self.assertEqual(validate_rows(rows, 2, 1), [])

    def test_config_rejects_wrong_counts_mode_and_tariff(self):
        row = dict(pk=1, che_do_dien='chua_phan_loai', tien_dien_moi_so=Decimal(4))
        for rows, total, change in [([row], 2, 1), ([row], 1, 0),
                                   ([{**row, 'che_do_dien': 'phi_co_dinh'}], 1, 1),
                                   ([{**row, 'tien_dien_moi_so': Decimal(5)}], 1, 1)]:
            with self.subTest(rows=rows, total=total), self.assertRaises(CommandError):
                validate_rows(rows, total, change)

    def _request(self, method, values):
        request = getattr(RequestFactory(), method)('/old/', values)
        request.user = SimpleNamespace(is_authenticated=True)
        return request

    def test_old_get_and_post_redirect_without_preparation(self):
        with patch.object(views_hoa_don_tu_dong, 'la_admin', return_value=True), \
             patch.object(views_hoa_don_tu_dong, '_scope', return_value=('2026-11', 3)), \
             patch.object(views_hoa_don_tu_dong.messages, 'warning'), \
             patch.object(views_hoa_don_tu_dong.monthly, 'run_month') as prepare:
            for method in ('get', 'post'):
                response = views_hoa_don.chot_chi_so_dien_hang_loat(self._request(method, {'thang': '11', 'nam': '2026', 'co_so': '3'}))
                self.assertEqual(response.status_code, 302)
                self.assertEqual(parse_qs(urlparse(response.url).query), {'review': ['auto'], 'period': ['2026-11'], 'co_so': ['3']})
            prepare.assert_not_called()

    def test_old_review_redirects_to_one_screen(self):
        request = self._request('get', {'review': 'monthly', 'thang': '11', 'nam': '2026'})
        with patch.object(views_hoa_don, 'la_admin', return_value=True), \
             patch.object(views_hoa_don_tu_dong, 'la_admin', return_value=True), \
             patch.object(views_hoa_don_tu_dong, '_scope', return_value=('2026-11', None)):
            response = views_hoa_don.quan_ly_hoa_don(request)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(parse_qs(urlparse(response.url).query), {'review': ['auto'], 'period': ['2026-11']})

    def test_legacy_route_denies_non_admin(self):
        with patch.object(views_hoa_don_tu_dong, 'la_admin', return_value=False), \
             patch.object(views_hoa_don_tu_dong.monthly, 'run_month') as prepare:
            response = views_hoa_don.chot_chi_so_dien_hang_loat(self._request('post', {}))
        self.assertEqual(response.status_code, 302)
        self.assertNotIn('review=auto', response.url)
        prepare.assert_not_called()

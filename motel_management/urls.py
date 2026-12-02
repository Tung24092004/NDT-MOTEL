from django.contrib import admin
from django.urls import path
from django.views.generic import RedirectView
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_safe
from core.views_chinh_sach import chinh_sach_ho_tro
from core.views_huong_dan import huong_dan_thue_phong, trung_tam_tro_giup
from core.views_dat_phong import dat_phong_cua_toi, chi_tiet_dat_phong_cua_toi, thanh_toan_coc_cua_toi
from core import views_payos
from core.views_quan_tri_dat_phong import (
    quan_ly_dat_phong as admin_quan_ly_dat_phong,
    chi_tiet_dat_phong as admin_chi_tiet_dat_phong,
    tu_choi_yeu_cau_dat_phong,
    xu_ly_yeu_cau_huy_dat_phong, hoan_tien_coc_huy_dat_phong,
)
from core.views_xac_nhan_coc import xac_nhan_dat_phong_va_tao_hop_dong, tu_choi_thanh_toan_coc
from core.views_yeu_cau_nguoi_o_cung import (
    quan_ly_yeu_cau_nguoi_o_cung, chi_tiet_yeu_cau_nguoi_o_cung,
    yeu_cau_nguoi_o_cung_bo_sung, duyet_yeu_cau_nguoi_o_cung,
    tu_choi_yeu_cau_nguoi_o_cung,
)
from core.views_chung_tu_danh_tinh_nguoi_o_cung import xem_chung_tu_danh_tinh_nguoi_o_cung
from core.views_nguoi_o_cung_tenant import nguoi_o_cung_cua_toi
from core.views_cap_tai_khoan_nguoi_o_cung import cap_tai_khoan_nguoi_o_cung
from core.views_yeu_cau_o_chung import (
    gui_yeu_cau_o_chung, legacy_roommate_entry, xu_ly_yeu_cau_o_chung,
    yeu_cau_o_chung_cua_toi, yeu_cau_o_chung_nhan,
)
from core.views_luu_tru_cua_toi import (
    huy_yeu_cau_roi_luu_tru_cua_toi, luu_tru_cua_toi,
    tao_yeu_cau_roi_luu_tru_cua_toi,
)
from core.views_yeu_cau_roi_luu_tru import (
    quan_ly_yeu_cau_roi_luu_tru, xu_ly_yeu_cau_roi_luu_tru,
)
from core.views_xac_minh_danh_tinh import tao_ma_xac_minh_danh_tinh, yeu_cau_xac_minh_danh_tinh
from core.views_xet_duyet_xac_minh_danh_tinh import (
    danh_sach_xac_minh_danh_tinh, chi_tiet_xac_minh_danh_tinh,
    xu_ly_xac_minh_danh_tinh,
)
from core.views_thong_bao import (
    thong_bao_admin,
    chi_tiet_thong_bao_admin,
    doc_thong_bao_admin,
    doc_tat_ca_thong_bao_admin,
    kiem_tra_thong_bao_admin_moi,
    kiem_tra_thong_bao_cua_toi_moi,
    resident_thong_bao_cua_toi,
    resident_chi_tiet_thong_bao_cua_toi,
    resident_kiem_tra_thong_bao_moi,
    mo_thong_bao,
)
from django.conf import settings
from django.conf.urls.static import static

# Nghiep vu: quan tri
from core.views_quan_tri import (
    home,
    dashboard_admin,
    quan_ly_dat_phong,
    chi_tiet_dat_phong,
    xu_ly_dat_phong,
    quan_ly_co_so,
    chi_tiet_co_so,
    tao_co_so,
    xu_ly_co_so,
)

# Nghiep vu: phong
from core.views_phong import (
    quan_ly_phong,
    tao_phong,
    sua_phong,
    xoa_phong,
)
from core.views_danh_sach_phong import danh_sach_phong
from core.views_chi_tiet_phong import chi_tiet_phong

# Nghiep vu: dat phong
from core.views_dat_phong import (
    dat_phong,
    huy_dat_phong_cua_toi,
)

# Nghiep vu: thong bao
from core.views_thong_bao import (
    thong_bao_cua_toi,
    chi_tiet_thong_bao_cua_toi,
    quan_ly_thong_bao,
    chi_tiet_thong_bao,
    tao_thong_bao,
    xu_ly_thong_bao,
)

# Nghiep vu: tai khoan
from core.views_tai_khoan import (
    doi_mat_khau,
    cap_nhat_thong_tin,
    tai_khoan,
)
from core.views_ho_so_cccd import (
    tai_anh_cccd,
    xem_anh_cccd,
    admin_xem_anh_cccd,
)

# Nghiep vu: dang nhap
from core.views_dang_ky import dang_ky
from core.views_dang_nhap import (
    dang_nhap,
    dang_xuat,
)

# Nghiep vu: nhat ky
from core.views_nhat_ky import (
    nhat_ky_thao_tac,
    chi_tiet_nhat_ky_thao_tac,
)

# Nghiep vu: hop dong
from core.views_tao_hop_dong import tao_hop_dong
from core.views_gui_hop_dong import gui_hop_dong_xac_nhan
from core.views_phan_hoi_hop_dong import chap_thuan_hop_dong, yeu_cau_chinh_sua_hop_dong, mo_lai_hop_dong_de_sua
from core.views_kich_hoat_hop_dong import kich_hoat_hop_dong
from core.views_hop_dong import (
    quan_ly_hop_dong,
    chi_tiet_hop_dong,
    xu_ly_hop_dong,
    sua_hop_dong,
    hop_dong_cua_toi,
    chi_tiet_hop_dong_cua_toi,
    gui_yeu_cau_tra_phong_cua_toi,
    huy_yeu_cau_tra_phong_cua_toi,
    quan_ly_yeu_cau_tra_phong,
    chi_tiet_yeu_cau_tra_phong,
    xu_ly_yeu_cau_tra_phong,
    tao_yeu_cau_nguoi_o_cung_cua_toi,
    tai_chung_tu_danh_tinh_nguoi_o_cung_cua_toi,
    huy_yeu_cau_nguoi_o_cung_cua_toi,
    gui_lai_yeu_cau_nguoi_o_cung_cua_toi,
    xuat_hop_dong_pdf,
    xuat_phu_luc_hop_dong_pdf,
)

# Nghiep vu: gia han
from core.views_gia_han import (
    xu_ly_yeu_cau_gia_han,
    gui_yeu_cau_gia_han,
    huy_yeu_cau_gia_han,
)

# Nghiep vu: hoa don
from core.views_hoa_don import (
    hoa_don_cua_toi,
    chi_tiet_hoa_don_cua_toi,
    quan_ly_hoa_don,
    bao_cao_cong_no,
    bao_cao_doanh_thu,
    xuat_bao_cao_doanh_thu,
    chot_chi_so_dien_hang_loat,
    chi_tiet_hoa_don,
    tao_hoa_don,
)

# Nghiep vu: thanh toan
from core.views_thanh_toan import (
    thanh_toan_hoa_don_cua_toi,
    xu_ly_hoa_don,
    xu_ly_du_thua_thanh_toan,
)
from core.views_chung_tu_thanh_toan import xem_anh_chung_tu_thanh_toan, xem_anh_chung_tu_thanh_toan_demo
from core.views_doi_soat_thanh_toan import doi_soat_ngoai_le_thanh_toan
from core.views_phat_hanh_hoa_don import phat_hanh_hoa_don, phat_hanh_hoa_don_hang_loat

# Nghiep vu: nguoi thue
from core.views_nguoi_thue import (
    quan_ly_nguoi_thue,
    chi_tiet_nguoi_thue,
)

# Nghiep vu: o ghep
from core.views_o_ghep import (
    quan_ly_yeu_cau_ghep_admin,
    dang_ky_ghep_phong,
    bat_tat_cho_phep_ghep,
    yeu_cau_ghep_cua_toi,
    chi_tiet_yeu_cau_ghep,
    xu_ly_yeu_cau_ghep,
)

# Nghiep vu: sua chua
from core.views_sua_chua import (
    quan_ly_sua_chua,
    chi_tiet_sua_chua,
    xu_ly_sua_chua,
    tao_sua_chua,
    yeu_cau_sua_chua_cua_toi,
    tao_yeu_cau_sua_chua,
    chi_tiet_yeu_cau_sua_chua_cua_toi,
)

# Nghiep vu: chinh sach
from core.views_chinh_sach import (
    quan_ly_chinh_sach,
    chi_tiet_chinh_sach,
    tao_chinh_sach,
    xu_ly_chinh_sach,
)

# Nghiep vu: smart room
from core.views_smart_room import (
    smart_room_dashboard,
    smart_access_control,
    quan_ly_nguoi_o_cung,
    tao_nguoi_o_cung,
    chi_tiet_nguoi_o_cung,
    xu_ly_nguoi_o_cung,
    quan_ly_face_profile,
    tao_face_profile,
    chi_tiet_face_profile,
    face_profile_image,
    face_profile_media,
    xu_ly_face_profile,
    nhan_dien_su_dung_phong,
    face_id_dang_ky,
    trang_xac_thuc_face_id,
    face_id_xac_thuc,
    tenant_smart_room_overview,
    tenant_smart_room_permissions,
    tenant_smart_room_face_id,
    resident_smart_room_face_id,
    resident_smart_room_permissions,
    resident_smart_room_history,
    tenant_smart_room_history,
    quyen_va_lich_su_ra_vao_cua_toi,
    quan_ly_quyen_ra_vao,
    tao_quyen_ra_vao,
    chi_tiet_quyen_ra_vao,
    xu_ly_quyen_ra_vao,
    quan_ly_lich_su_ra_vao,
    tao_lich_su_ra_vao,
    chi_tiet_lich_su_ra_vao,
    xu_ly_lich_su_ra_vao,
)


from core.views_lich_su_giao_dich import transaction_detail, transaction_history

urlpatterns = [
    path("webhooks/payos/", views_payos.webhook, name="payos_webhook"),
    path("thanh-toan/payos/<str:kind>/<int:pk>/tao/", views_payos.start, name="payos_start"),
    path("thanh-toan/payos/<int:order_code>/", views_payos.payment, name="payos_payment"),
    path("thanh-toan/payos/<int:order_code>/trang-thai/", views_payos.payment_status, name="payos_status"),
    path("thanh-toan/payos/<int:order_code>/qr/", views_payos.payment_qr, name="payos_qr"),
    path("quan-tri/ngan-hang/", views_payos.bank_admin, name="payos_bank_channel"),
    path("quan-tri/ngan-hang/giao-dich/", transaction_history, {"admin_only": True}, name="payos_bank_history"),
    path("giao-dich-cua-toi/", transaction_history, name="giao_dich_cua_toi"),
    path("giao-dich/<str:source>/<int:pk>/", transaction_detail, name="giao_dich_detail"),
    path("quan-tri/ngan-hang/doi-soat/", views_payos.bank_admin, {"screen": "review"}, name="payos_bank_reconciliation"),
    path("quan-tri/ngan-hang/giao-dich/<int:pk>/", views_payos.bank_event, name="payos_bank_event"),
    path("quan-tri/ngan-hang/giao-dich/<int:pk>/xu-ly/", views_payos.bank_review, name="payos_bank_review"),
    path("quan-tri/ngan-hang/yeu-cau/<int:pk>/kiem-tra/", views_payos.bank_refresh, name="payos_bank_refresh"),
    path('thanh-toan/chung-tu/<int:id>/anh/', xem_anh_chung_tu_thanh_toan, name='anh_chung_tu_thanh_toan'),
    path('thanh-toan/demo-chung-tu/<int:id>/anh/', xem_anh_chung_tu_thanh_toan_demo, name='anh_chung_tu_thanh_toan_demo'),
    path('dat-phong-cua-toi/', dat_phong_cua_toi, name='dat_phong_cua_toi'),
    path('dat-phong-cua-toi/<int:id>/', chi_tiet_dat_phong_cua_toi, name='chi_tiet_dat_phong_cua_toi'),
    path('dat-phong-cua-toi/<int:id>/thanh-toan-coc/', thanh_toan_coc_cua_toi, name='thanh_toan_coc_cua_toi'),
    path(
        'dat-phong/<int:id>/thanh-toan-coc/',
        csrf_exempt(require_safe(RedirectView.as_view(
            pattern_name='thanh_toan_coc_cua_toi',
            permanent=False,
        ))),
        name='thanh_toan_coc_legacy',
    ),
    path('dat-phong-cua-toi/<int:id>/huy/', huy_dat_phong_cua_toi, name='huy_dat_phong_cua_toi'),
    path('chinh-sach-ho-tro/', chinh_sach_ho_tro, name='chinh_sach_ho_tro'),

    # =====================================================
    # DJANGO ADMIN
    # =====================================================

    path(
        "admin/",
        admin.site.urls
    ),

    # =====================================================
    # TRANG CHỦ
    # =====================================================

    path(
        "",
        home,
        name="home"
    ),

    path(
        "huong-dan-thue-phong/",
        huong_dan_thue_phong,
        name="huong_dan_thue_phong"
    ),

    path(
        "trung-tam-tro-giup/",
        trung_tam_tro_giup,
        name="trung_tam_tro_giup"
    ),

    # =====================================================
    # PHÒNG - NGƯỜI DÙNG
    # =====================================================

    path(
        "phong/",
        danh_sach_phong,
        name="danh_sach_phong"
    ),

    path(
        "phong/<int:id>/",
        chi_tiet_phong,
        name="chi_tiet_phong"
    ),

    path(
        "phong/<int:id>/dat/",
        dat_phong,
        name="dat_phong"
    ),

    # =====================================================
    # Ở GHÉP - NGƯỜI THUÊ
    # =====================================================

    path(
        "phong/<int:id>/dang-ky-ghep/",
        legacy_roommate_entry,
        name="dang_ky_ghep_phong"
    ),

    path(
        "hop-dong/<int:id>/bat-tat-ghep/",
        bat_tat_cho_phep_ghep,
        name="bat_tat_cho_phep_ghep"
    ),

    path(
        "yeu-cau-ghep-cua-toi/",
        yeu_cau_ghep_cua_toi,
        name="yeu_cau_ghep_cua_toi"
    ),

    path(
        "quan-ly-yeu-cau-ghep/",
        quan_ly_yeu_cau_ghep_admin,
        name="quan_ly_yeu_cau_ghep"
    ),

    path(
        "yeu-cau-ghep/<int:id>/",
        chi_tiet_yeu_cau_ghep,
        name="chi_tiet_yeu_cau_ghep"
    ),

    path(
        "yeu-cau-ghep/<int:id>/xu-ly/",
        xu_ly_yeu_cau_ghep,
        name="xu_ly_yeu_cau_ghep"
    ),

    path("yeu-cau-o-chung/", yeu_cau_o_chung_cua_toi, name="yeu_cau_o_chung_cua_toi"),
    path("yeu-cau-o-chung/gui/<int:contract_id>/", gui_yeu_cau_o_chung, name="gui_yeu_cau_o_chung"),
    path("yeu-cau-o-chung/nhan/", yeu_cau_o_chung_nhan, name="yeu_cau_o_chung_nhan"),
    path("yeu-cau-o-chung/<int:request_id>/xu-ly/", xu_ly_yeu_cau_o_chung, name="xu_ly_yeu_cau_o_chung"),

    # =====================================================
    # TÀI KHOẢN
    # =====================================================

    path(
        "dang-ky/",
        dang_ky,
        name="dang_ky"
    ),

    path(
        "dang-nhap/",
        dang_nhap,
        name="dang_nhap"
    ),

    path(
        "dang-xuat/",
        dang_xuat,
        name="dang_xuat"
    ),

    path(
        "tai-khoan/",
        tai_khoan,
        name="tai_khoan"
    ),

    path(
        "tai-khoan/cccd/<str:side>/tai-len/",
        tai_anh_cccd,
        name="tai_anh_cccd",
    ),

    path(
        "tai-khoan/cccd/<str:side>/anh/",
        xem_anh_cccd,
        name="xem_anh_cccd",
    ),

    path(
        "tai-khoan/nhan-dien-su-dung-phong/",
        nhan_dien_su_dung_phong,
        name="nhan_dien_su_dung_phong"
    ),

    path(
        "tai-khoan/smart-room/",
        tenant_smart_room_overview,
        name="tenant_smart_room_overview"
    ),

    path(
        "tai-khoan/smart-room/quyen-ra-vao/",
        tenant_smart_room_permissions,
        name="tenant_smart_room_permissions"
    ),

    path(
        "tai-khoan/smart-room/face-id/",
        tenant_smart_room_face_id,
        name="tenant_smart_room_face_id"
    ),
    path(
        "tai-khoan/luu-tru-cua-toi/face-id/",
        resident_smart_room_face_id,
        name="resident_smart_room_face_id"
    ),
    path(
        "tai-khoan/luu-tru-cua-toi/quyen-ra-vao/",
        resident_smart_room_permissions,
        name="resident_smart_room_permissions"
    ),
    path(
        "tai-khoan/luu-tru-cua-toi/lich-su-ra-vao/",
        resident_smart_room_history,
        name="resident_smart_room_history"
    ),

    path(
        "tai-khoan/smart-room/lich-su-ra-vao/",
        tenant_smart_room_history,
        name="tenant_smart_room_history"
    ),

    path(
        "tai-khoan/quyen-va-lich-su-ra-vao/",
        quyen_va_lich_su_ra_vao_cua_toi,
        name="quyen_va_lich_su_ra_vao_cua_toi"
    ),

    path(
        "tai-khoan/dat-phong/<int:id>/huy/",
        huy_dat_phong_cua_toi,
        name="huy_dat_phong_cua_toi_legacy"
    ),

    path(
        "tai-khoan/doi-mat-khau/",
        doi_mat_khau,
        name="doi_mat_khau_user"
    ),

    path(
        "tai-khoan/cap-nhat/",
        cap_nhat_thong_tin,
        name="cap_nhat_thong_tin"
    ),

    path(
        "doi-mat-khau/",
        doi_mat_khau,
        name="doi_mat_khau"
    ),

    path(
        "cap-nhat-thong-tin/",
        RedirectView.as_view(pattern_name="cap_nhat_thong_tin", permanent=False),
        name="cap_nhat_thong_tin_legacy"
    ),

    # =====================================================
    # HỢP ĐỒNG CỦA TÔI - NGƯỜI THUÊ
    # =====================================================

    path(
        "hop-dong-cua-toi/",
        hop_dong_cua_toi,
        name="hop_dong_cua_toi"
    ),

    path(
        "hop-dong-cua-toi/<int:id>/",
        chi_tiet_hop_dong_cua_toi,
        name="chi_tiet_hop_dong_cua_toi"
    ),
    path("hop-dong-cua-toi/<int:id>/tra-phong/", gui_yeu_cau_tra_phong_cua_toi, name="gui_yeu_cau_tra_phong_cua_toi"),
    path("hop-dong-cua-toi/<int:id>/tra-phong/<int:request_id>/huy/", huy_yeu_cau_tra_phong_cua_toi, name="huy_yeu_cau_tra_phong_cua_toi"),
    path("quan-tri/tra-phong/", quan_ly_yeu_cau_tra_phong, name="quan_ly_yeu_cau_tra_phong"),
    path("quan-tri/tra-phong/<int:request_id>/", chi_tiet_yeu_cau_tra_phong, name="chi_tiet_yeu_cau_tra_phong"),
    path("quan-tri/tra-phong/<int:request_id>/xu-ly/", xu_ly_yeu_cau_tra_phong, name="xu_ly_yeu_cau_tra_phong"),
    path("tai-khoan/nguoi-o-cung/", nguoi_o_cung_cua_toi, name="nguoi_o_cung_cua_toi"),
    path("tai-khoan/luu-tru-cua-toi/", luu_tru_cua_toi, name="luu_tru_cua_toi"),
    path("tai-khoan/nguoi-o-cung/<int:residency_id>/ma-xac-minh/", tao_ma_xac_minh_danh_tinh, name="tao_ma_xac_minh_danh_tinh"),
    path("tai-khoan/xac-minh-danh-tinh/", yeu_cau_xac_minh_danh_tinh, name="yeu_cau_xac_minh_danh_tinh"),
    path("quan-tri/xac-minh-danh-tinh/", danh_sach_xac_minh_danh_tinh, name="danh_sach_xac_minh_danh_tinh"),
    path("quan-tri/xac-minh-danh-tinh/<int:claim_id>/", chi_tiet_xac_minh_danh_tinh, name="chi_tiet_xac_minh_danh_tinh"),
    path("quan-tri/xac-minh-danh-tinh/<int:claim_id>/<str:action>/", xu_ly_xac_minh_danh_tinh, name="xu_ly_xac_minh_danh_tinh"),
    path("hop-dong-cua-toi/<int:id>/nguoi-o-cung/", tao_yeu_cau_nguoi_o_cung_cua_toi, name="tao_yeu_cau_nguoi_o_cung_cua_toi"),
    path(
        "hop-dong-cua-toi/<int:contract_id>/nguoi-o-cung/<int:residency_id>/cap-tai-khoan/",
        cap_tai_khoan_nguoi_o_cung,
        name="cap_tai_khoan_nguoi_o_cung",
    ),
    path("yeu-cau-nguoi-o-cung/<int:request_id>/chung-tu/", tai_chung_tu_danh_tinh_nguoi_o_cung_cua_toi, name="tai_chung_tu_danh_tinh_nguoi_o_cung_cua_toi"),
    path("chung-tu-danh-tinh-nguoi-o-cung/<int:evidence_id>/", xem_chung_tu_danh_tinh_nguoi_o_cung, name="xem_chung_tu_danh_tinh_nguoi_o_cung"),
    path("yeu-cau-nguoi-o-cung/<int:request_id>/huy/", huy_yeu_cau_nguoi_o_cung_cua_toi, name="huy_yeu_cau_nguoi_o_cung_cua_toi"),
    path("yeu-cau-nguoi-o-cung/<int:request_id>/gui-lai/", gui_lai_yeu_cau_nguoi_o_cung_cua_toi, name="gui_lai_yeu_cau_nguoi_o_cung_cua_toi"),
    path("quan-tri/yeu-cau-nguoi-o-cung/", quan_ly_yeu_cau_nguoi_o_cung, name="quan_ly_yeu_cau_nguoi_o_cung"),
    path("quan-tri/yeu-cau-nguoi-o-cung/<int:request_id>/", chi_tiet_yeu_cau_nguoi_o_cung, name="chi_tiet_yeu_cau_nguoi_o_cung"),
    path("quan-tri/yeu-cau-nguoi-o-cung/<int:request_id>/bo-sung/", yeu_cau_nguoi_o_cung_bo_sung, name="yeu_cau_nguoi_o_cung_bo_sung"),
    path("quan-tri/yeu-cau-nguoi-o-cung/<int:request_id>/duyet/", duyet_yeu_cau_nguoi_o_cung, name="duyet_yeu_cau_nguoi_o_cung"),
    path("quan-tri/yeu-cau-nguoi-o-cung/<int:request_id>/tu-choi/", tu_choi_yeu_cau_nguoi_o_cung, name="tu_choi_yeu_cau_nguoi_o_cung"),
    path("hop-dong-cua-toi/<int:id>/chap-thuan/", chap_thuan_hop_dong, name="chap_thuan_hop_dong"),
    path("hop-dong-cua-toi/<int:id>/yeu-cau-chinh-sua/", yeu_cau_chinh_sua_hop_dong, name="yeu_cau_chinh_sua_hop_dong"),

    # -----------------------------------------------------
    # GIA HẠN HỢP ĐỒNG - NGƯỜI THUÊ
    # -----------------------------------------------------

    path(
        "hop-dong-cua-toi/<int:id>/gia-han/",
        gui_yeu_cau_gia_han,
        name="gui_yeu_cau_gia_han"
    ),

    path(
        "yeu-cau-gia-han/<int:id>/huy/",
        huy_yeu_cau_gia_han,
        name="huy_yeu_cau_gia_han"
    ),

    # =====================================================
    # HỢP ĐỒNG - XUẤT PDF
    # =====================================================

    path(
        "hop-dong/<int:id>/xuat-pdf/",
        xuat_hop_dong_pdf,
        name="xuat_hop_dong_pdf"
    ),
    path(
        "hop-dong/phu-luc/<int:id>/xuat-pdf/",
        xuat_phu_luc_hop_dong_pdf,
        name="xuat_phu_luc_hop_dong_pdf"
    ),

    # =====================================================
    # HÓA ĐƠN CỦA TÔI - NGƯỜI THUÊ
    # =====================================================

    path(
        "hoa-don-cua-toi/",
        hoa_don_cua_toi,
        name="hoa_don_cua_toi"
    ),

    path(
        "hoa-don-cua-toi/<int:id>/",
        chi_tiet_hoa_don_cua_toi,
        name="chi_tiet_hoa_don_cua_toi"
    ),

    path(
        "hoa-don-cua-toi/<int:id>/thanh-toan/",
        thanh_toan_hoa_don_cua_toi,
        name="thanh_toan_hoa_don_cua_toi"
    ),

    # =====================================================
    # THÔNG BÁO CỦA TÔI
    # =====================================================

    path(
        "thong-bao-cua-toi/",
        thong_bao_cua_toi,
        name="thong_bao_cua_toi"
    ),

    path(
        "thong-bao-cua-toi/kiem-tra-moi/",
        kiem_tra_thong_bao_cua_toi_moi,
        name="kiem_tra_thong_bao_cua_toi_moi"
    ),
    path("tai-khoan/luu-tru-cua-toi/thong-bao/", resident_thong_bao_cua_toi,
         name="resident_thong_bao_cua_toi"),
    path("tai-khoan/luu-tru-cua-toi/thong-bao/kiem-tra-moi/", resident_kiem_tra_thong_bao_moi,
         name="resident_kiem_tra_thong_bao_moi"),
    path("thong-bao/<int:id>/mo/", mo_thong_bao, name="mo_thong_bao"),
    path("tai-khoan/luu-tru-cua-toi/thong-bao/<int:id>/", resident_chi_tiet_thong_bao_cua_toi,
         name="resident_chi_tiet_thong_bao_cua_toi"),
    path("tai-khoan/luu-tru-cua-toi/yeu-cau-roi-luu-tru/", tao_yeu_cau_roi_luu_tru_cua_toi,
         name="tao_yeu_cau_roi_luu_tru_cua_toi"),
    path("tai-khoan/luu-tru-cua-toi/yeu-cau-roi-luu-tru/<int:id>/huy/", huy_yeu_cau_roi_luu_tru_cua_toi,
         name="huy_yeu_cau_roi_luu_tru_cua_toi"),

    path(
        "thong-bao-cua-toi/<int:id>/",
        chi_tiet_thong_bao_cua_toi,
        name="chi_tiet_thong_bao_cua_toi"
    ),

    # =====================================================
    # DASHBOARD ADMIN
    # =====================================================

    path(
        "dashboard-admin/",
        dashboard_admin,
        name="dashboard_admin"
    ),

    path(
        "thong-bao-admin/",
        thong_bao_admin,
        name="thong_bao_admin"
    ),

    path(
        "thong-bao-admin/kiem-tra-moi/",
        kiem_tra_thong_bao_admin_moi,
        name="kiem_tra_thong_bao_admin_moi"
    ),

    path(
        "thong-bao-admin/doc-tat-ca/",
        doc_tat_ca_thong_bao_admin,
        name="doc_tat_ca_thong_bao_admin"
    ),

    path(
        "thong-bao-admin/<int:id>/",
        chi_tiet_thong_bao_admin,
        name="chi_tiet_thong_bao_admin"
    ),

    path(
        "thong-bao-admin/<int:id>/doc/",
        doc_thong_bao_admin,
        name="doc_thong_bao_admin"
    ),

    # =====================================================
    # ADMIN - NHẬT KÝ THAO TÁC
    # =====================================================

    path(
        "nhat-ky-thao-tac/",
        nhat_ky_thao_tac,
        name="nhat_ky_thao_tac"
    ),

    path(
        "nhat-ky-thao-tac/<int:id>/",
        chi_tiet_nhat_ky_thao_tac,
        name="chi_tiet_nhat_ky_thao_tac"
    ),

    # =====================================================
    # QUẢN LÝ PHÒNG
    # =====================================================

    path(
        "quan-ly-phong/",
        quan_ly_phong,
        name="quan_ly_phong"
    ),

    path(
        "quan-ly-phong/tao/",
        tao_phong,
        name="tao_phong"
    ),

    path(
        "quan-ly-phong/<int:id>/sua/",
        sua_phong,
        name="sua_phong"
    ),

    path(
        "quan-ly-phong/<int:id>/xoa/",
        xoa_phong,
        name="xoa_phong"
    ),

    # =====================================================
    # QUẢN LÝ ĐẶT PHÒNG
    # =====================================================

    path(
        "quan-ly-dat-phong/",
        admin_quan_ly_dat_phong,
        name="quan_ly_dat_phong"
    ),

    path(
        "quan-ly-dat-phong/<int:id>/",
        admin_chi_tiet_dat_phong,
        name="chi_tiet_dat_phong"
    ),

    path(
        "quan-ly-dat-phong/<int:id>/xac-nhan-va-tao-hop-dong/",
        xac_nhan_dat_phong_va_tao_hop_dong,
        name="xac_nhan_dat_phong_va_tao_hop_dong"
    ),

    path(
        "quan-ly-dat-phong/<int:id>/tu-choi-coc/",
        tu_choi_thanh_toan_coc,
        name="tu_choi_thanh_toan_coc"
    ),

    path(
        "quan-ly-dat-phong/<int:id>/tu-choi-yeu-cau/",
        tu_choi_yeu_cau_dat_phong,
        name="tu_choi_yeu_cau_dat_phong"
    ),
    path("quan-ly-dat-phong/<int:id>/xu-ly-yeu-cau-huy/", xu_ly_yeu_cau_huy_dat_phong, name="xu_ly_yeu_cau_huy_dat_phong"),
    path("quan-ly-dat-phong/<int:id>/hoan-coc-huy/", hoan_tien_coc_huy_dat_phong, name="hoan_tien_coc_huy_dat_phong"),

    path(
        "quan-ly-dat-phong/<int:id>/xu-ly/",
        xu_ly_dat_phong,
        name="xu_ly_dat_phong"
    ),

    path(
        "quan-ly-dat-phong/<int:dat_phong_id>/tao-hop-dong/",
        tao_hop_dong,
        name="tao_hop_dong"
    ),

    # =====================================================
    # QUẢN LÝ HỢP ĐỒNG - ADMIN
    # =====================================================

    path(
        "quan-ly-hop-dong/",
        quan_ly_hop_dong,
        name="quan_ly_hop_dong"
    ),

    path(
        "quan-ly-hop-dong/<int:id>/",
        chi_tiet_hop_dong,
        name="chi_tiet_hop_dong"
    ),

    path(
        "quan-ly-hop-dong/<int:id>/sua/",
        sua_hop_dong,
        name="sua_hop_dong"
    ),

    path(
        "quan-ly-hop-dong/<int:id>/gui-xac-nhan/",
        gui_hop_dong_xac_nhan,
        name="gui_hop_dong_xac_nhan"
    ),
    path("quan-ly-hop-dong/<int:id>/mo-lai-de-sua/", mo_lai_hop_dong_de_sua, name="mo_lai_hop_dong_de_sua"),
    path("quan-ly-hop-dong/<int:id>/kich-hoat/", kich_hoat_hop_dong, name="kich_hoat_hop_dong"),

    path(
        "quan-ly-hop-dong/<int:id>/xu-ly/",
        xu_ly_hop_dong,
        name="xu_ly_hop_dong"
    ),


    path(
        "quan-ly-hop-dong/yeu-cau-gia-han/<int:id>/xu-ly/",
        xu_ly_yeu_cau_gia_han,
        name="xu_ly_yeu_cau_gia_han"
    ),

    # =====================================================
    # QUẢN LÝ HÓA ĐƠN - ADMIN
    # =====================================================


    path(
        "quan-ly-nguoi-thue/",
        quan_ly_nguoi_thue,
        name="quan_ly_nguoi_thue",
    ),
    path(
        "quan-ly-nguoi-thue/<int:id>/",
        chi_tiet_nguoi_thue,
        name="chi_tiet_nguoi_thue",
    ),


    path(
        "quan-ly-nguoi-thue/<int:id>/cccd/<str:side>/anh/",
        admin_xem_anh_cccd,
        name="admin_xem_anh_cccd",
    ),

    path(
        "quan-ly-hoa-don/",
        quan_ly_hoa_don,
        name="quan_ly_hoa_don"
    ),

    path(
        "quan-ly-hoa-don/tao/",
        tao_hoa_don,
        name="tao_hoa_don"
    ),

    path(
        "quan-ly-hoa-don/bao-cao-cong-no/",
        bao_cao_cong_no,
        name="bao_cao_cong_no"
    ),

    path(
        "quan-ly-hoa-don/thong-ke-doanh-thu/",
        bao_cao_doanh_thu,
        name="bao_cao_doanh_thu",
    ),
    path(
        "quan-ly-hoa-don/thong-ke-doanh-thu/xuat/",
        xuat_bao_cao_doanh_thu,
        name="xuat_bao_cao_doanh_thu",
    ),

    path(
        "quan-ly-thanh-toan/doi-soat-ngoai-le/",
        doi_soat_ngoai_le_thanh_toan,
        name="doi_soat_ngoai_le_thanh_toan",
    ),

    path(
        "quan-ly-hoa-don/chot-chi-so-hang-loat/",
        chot_chi_so_dien_hang_loat,
        name="chot_chi_so_dien_hang_loat"
    ),

    path(
        "quan-ly-hoa-don/<int:id>/",
        chi_tiet_hoa_don,
        name="chi_tiet_hoa_don"
    ),
    path("quan-ly-hoa-don/<int:id>/phat-hanh/", phat_hanh_hoa_don, name="phat_hanh_hoa_don"),
    path("quan-ly-hoa-don/phat-hanh-hang-loat/", phat_hanh_hoa_don_hang_loat, name="phat_hanh_hoa_don_hang_loat"),

    path(
        "quan-ly-hoa-don/<int:id>/xu-ly/",
        xu_ly_hoa_don,
        name="xu_ly_hoa_don"
    ),
    path(
        "quan-ly-thanh-toan/du-thua/<int:id>/xu-ly/",
        xu_ly_du_thua_thanh_toan,
        name="xu_ly_du_thua_thanh_toan",
    ),

    # =====================================================
    # QUẢN LÝ YÊU CẦU SỬA CHỮA
    # =====================================================

    path(
        "quan-ly-sua-chua/",
        quan_ly_sua_chua,
        name="quan_ly_sua_chua"
    ),

    path(
        "quan-ly-sua-chua/<int:id>/",
        chi_tiet_sua_chua,
        name="chi_tiet_sua_chua"
    ),

    path(
        "quan-ly-sua-chua/<int:id>/xu-ly/",
        xu_ly_sua_chua,
        name="xu_ly_sua_chua"
    ),

    path(
        "tao-sua-chua/",
        tao_sua_chua,
        name="tao_sua_chua"
    ),

    path(
        "yeu-cau-sua-chua-cua-toi/",
        yeu_cau_sua_chua_cua_toi,
        name="yeu_cau_sua_chua_cua_toi"
    ),

    path(
        "yeu-cau-sua-chua-cua-toi/tao/",
        tao_yeu_cau_sua_chua,
        name="tao_yeu_cau_sua_chua"
    ),

    path(
        "yeu-cau-sua-chua-cua-toi/<int:id>/",
        chi_tiet_yeu_cau_sua_chua_cua_toi,
        name="chi_tiet_yeu_cau_sua_chua_cua_toi"
    ),

    # =====================================================
    # QUẢN LÝ CHÍNH SÁCH HỖ TRỢ
    # =====================================================

    path(
        "quan-ly-chinh-sach/",
        quan_ly_chinh_sach,
        name="quan_ly_chinh_sach"
    ),

    path(
        "quan-ly-chinh-sach/tao/",
        tao_chinh_sach,
        name="tao_chinh_sach"
    ),

    path(
        "quan-ly-chinh-sach/<int:id>/",
        chi_tiet_chinh_sach,
        name="chi_tiet_chinh_sach"
    ),

    path(
        "quan-ly-chinh-sach/<int:id>/xu-ly/",
        xu_ly_chinh_sach,
        name="xu_ly_chinh_sach"
    ),

    # =====================================================
    # QUẢN LÝ THÔNG BÁO - ADMIN
    # =====================================================

    path(
        "quan-ly-thong-bao/",
        quan_ly_thong_bao,
        name="quan_ly_thong_bao"
    ),

    path(
        "quan-ly-thong-bao/tao/",
        tao_thong_bao,
        name="tao_thong_bao"
    ),

    path(
        "quan-ly-thong-bao/<int:id>/",
        chi_tiet_thong_bao,
        name="chi_tiet_thong_bao"
    ),

    path(
        "quan-ly-thong-bao/<int:id>/xu-ly/",
        xu_ly_thong_bao,
        name="xu_ly_thong_bao"
    ),

    # =====================================================
    # QUẢN LÝ CƠ SỞ
    # =====================================================

    path(
        "quan-ly-co-so/",
        quan_ly_co_so,
        name="quan_ly_co_so"
    ),

    path(
        "quan-ly-co-so/tao/",
        tao_co_so,
        name="tao_co_so"
    ),

    path(
        "quan-ly-co-so/<int:id>/",
        chi_tiet_co_so,
        name="chi_tiet_co_so"
    ),

    path(
        "quan-ly-co-so/<int:id>/xu-ly/",
        xu_ly_co_so,
        name="xu_ly_co_so"
    ),

    # =====================================================
    # SMART ROOM - DASHBOARD
    # =====================================================

    path(
        "smart-room/",
        smart_room_dashboard,
        name="smart_room_dashboard"
    ),

    # =====================================================
    # SMART ROOM - ACCESS CONTROL
    # =====================================================

    path(
        "smart-room/access-control/",
        smart_access_control,
        name="smart_access_control"
    ),

    # =====================================================
    # SMART ROOM - NGƯỜI Ở CÙNG
    # =====================================================

    path(
        "smart-room/nguoi-o-cung/",
        quan_ly_nguoi_o_cung,
        name="quan_ly_nguoi_o_cung"
    ),
    path("smart-room/nguoi-o-cung/yeu-cau-roi-luu-tru/", quan_ly_yeu_cau_roi_luu_tru,
         name="quan_ly_yeu_cau_roi_luu_tru"),
    path("smart-room/nguoi-o-cung/yeu-cau-roi-luu-tru/<int:id>/xu-ly/", xu_ly_yeu_cau_roi_luu_tru,
         name="xu_ly_yeu_cau_roi_luu_tru"),

    path(
        "smart-room/nguoi-o-cung/tao/",
        tao_nguoi_o_cung,
        name="tao_nguoi_o_cung"
    ),

    path(
        "smart-room/nguoi-o-cung/<int:id>/",
        chi_tiet_nguoi_o_cung,
        name="chi_tiet_nguoi_o_cung"
    ),

    path(
        "smart-room/nguoi-o-cung/<int:id>/xu-ly/",
        xu_ly_nguoi_o_cung,
        name="xu_ly_nguoi_o_cung"
    ),

    # =====================================================
    # SMART ROOM - FACE PROFILE
    # =====================================================

    path(
        "smart-room/face-profile/",
        quan_ly_face_profile,
        name="quan_ly_face_profile"
    ),

    path(
        "smart-room/face-profile/tao/",
        tao_face_profile,
        name="tao_face_profile"
    ),

    path(
        "smart-room/face-profile/<int:id>/",
        chi_tiet_face_profile,
        name="chi_tiet_face_profile"
    ),

    path(
        "smart-room/face-profile/<int:id>/xu-ly/",
        xu_ly_face_profile,
        name="xu_ly_face_profile"
    ),

    path(
        "smart-room/face-profile/<int:id>/anh/",
        face_profile_image,
        name="face_profile_image"
    ),

    # =====================================================
    # SMART ROOM - FACE ID ĐĂNG KÝ WEBCAM
    # =====================================================

    path(
        "smart-room/face-profile/<int:id>/dang-ky/",
        face_id_dang_ky,
        name="face_id_dang_ky"
    ),

    path(
        "media/face_profiles/<path:path>",
        face_profile_media,
        name="face_profile_media"
    ),

    path(
        "smart-room/face-id/",
        trang_xac_thuc_face_id,
        name="trang_xac_thuc_face_id"
    ),

    path(
        "smart-room/face-id/xac-thuc/",
        face_id_xac_thuc,
        name="face_id_xac_thuc"
    ),

    # =====================================================
    # SMART ROOM - QUYỀN RA VÀO
    # =====================================================

    path(
        "smart-room/quyen-ra-vao/",
        quan_ly_quyen_ra_vao,
        name="quan_ly_quyen_ra_vao"
    ),

    path(
        "smart-room/quyen-ra-vao/tao/",
        tao_quyen_ra_vao,
        name="tao_quyen_ra_vao"
    ),

    path(
        "smart-room/quyen-ra-vao/<int:id>/",
        chi_tiet_quyen_ra_vao,
        name="chi_tiet_quyen_ra_vao"
    ),

    path(
        "smart-room/quyen-ra-vao/<int:id>/xu-ly/",
        xu_ly_quyen_ra_vao,
        name="xu_ly_quyen_ra_vao"
    ),

    # =====================================================
    # SMART ROOM - LỊCH SỬ RA VÀO
    # =====================================================

    path(
        "smart-room/lich-su-ra-vao/",
        quan_ly_lich_su_ra_vao,
        name="quan_ly_lich_su_ra_vao"
    ),

    path(
        "smart-room/lich-su-ra-vao/tao/",
        tao_lich_su_ra_vao,
        name="tao_lich_su_ra_vao"
    ),

    path(
        "smart-room/lich-su-ra-vao/<int:id>/",
        chi_tiet_lich_su_ra_vao,
        name="chi_tiet_lich_su_ra_vao"
    ),

    path(
        "smart-room/lich-su-ra-vao/<int:id>/xu-ly/",
        xu_ly_lich_su_ra_vao,
        name="xu_ly_lich_su_ra_vao"
    ),
]


# =====================================================
# MEDIA FILES
# =====================================================

if settings.DEBUG:
    urlpatterns += static(
        settings.MEDIA_URL,
        document_root=settings.MEDIA_ROOT
    )

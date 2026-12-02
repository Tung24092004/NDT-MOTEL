# Bản đồ mã nguồn Phase 1

| Chức năng | URL | View | Service/hàm nghiệp vụ | Model | Template |
|---|---|---|---|---|---|
| Danh sách phòng công khai | `/phong/` | `core.views_phong.danh_sach_phong` | `Phong.so_nguoi_dang_o`, `dieu_kien_o_ghep`, `gallery_phong` | `Phong`, `HopDong`, `HinhAnhPhong` | `templates/core/danh_sach_phong.html`, `static/css/room_detail.css` |
| Chi tiết phòng công khai | `/phong/<id>/` | `core.views_phong.chi_tiet_phong` | `core.dich_vu.dieu_kien_o_ghep.dieu_kien_o_ghep` | `Phong`, `HopDong`, `NguoiThue`, `YeuCauGhepNguoi` | `templates/core/chi_tiet_phong.html`, `static/css/room_detail.css`, `static/js/room_detail.js` |
| Quản lý/sửa phòng admin | `/quan-ly-phong/`, `/quan-ly-phong/<id>/sua/` | `core.views_phong.quan_ly_phong`, `sua_phong` | `Phong.dong_bo_trang_thai`, `core.dich_vu.luu_tru.cap_nhat_trang_thai_luu_tru` | `Phong`, `CoSo`, `HopDong`, `NguoiThue`, `FaceProfile`, `QuyenRaVao` | `templates/core/quan_ly_phong.html`, `templates/core/sua_phong.html`, `static/css/room_management.css` |
| Tài khoản người thuê | `/tai-khoan/`, `/tai-khoan/cap-nhat/` | `core.views_tai_khoan.tai_khoan`, `cap_nhat_thong_tin` | `_lay_nguoi_thue_dang_dang_nhap`, truy vấn hợp đồng/hóa đơn/thông báo theo tài khoản | `User`, `NguoiThue`, `DatPhong`, `HopDong`, `HoaDon`, `ThongBao` | `templates/core/tai_khoan.html`, `templates/core/cap_nhat_thong_tin.html`, `static/css/tenant/tai_khoan.css` |
| Tạo hợp đồng từ đặt phòng | `/quan-ly-dat-phong/<id>/tao-hop-dong/`, `/quan-ly-dat-phong/<id>/xac-nhan-va-tao-hop-dong/` | `core.views_hop_dong.tao_hop_dong`, `core.views_quan_tri_dat_phong.xac_nhan_dat_phong_va_tao_hop_dong` | `core.dich_vu.ngay_thue.tinh_ngay_ket_thuc_theo_thang`, `core.dich_vu.hop_dong.confirm_deposit_and_create_contract` | `DatPhong`, `HopDong`, `Phong`, `NguoiThue`, `ThanhToanCocDatPhong` | `templates/core/tao_hop_dong.html`, `templates/core/chi_tiet_dat_phong.html` |
| Quản lý hợp đồng admin | `/quan-ly-hop-dong/`, `/quan-ly-hop-dong/<id>/` | `core.views_hop_dong.quan_ly_hop_dong`, `chi_tiet_hop_dong` | `cap_nhat_trang_thai_hop_dong`, `cap_nhat_trang_thai_phong_theo_hop_dong` | `HopDong`, `DatPhong`, `Phong`, `NguoiThue`, `LichSuHopDong`, `QuyenRaVao` | `templates/core/quan_ly_hop_dong.html`, `templates/core/chi_tiet_hop_dong.html`, `static/css/contract_management.css` |
| Hợp đồng của tôi | `/hop-dong-cua-toi/`, `/hop-dong-cua-toi/<id>/` | `core.views_hop_dong.hop_dong_cua_toi`, `chi_tiet_hop_dong_cua_toi` | `cap_nhat_trang_thai_hop_dong`, `YeucauGiaHanHopDong` queryset | `HopDong`, `NguoiThue`, `YeuCauGiaHanHopDong` | `templates/core/hop_dong_cua_toi.html`, `templates/core/chi_tiet_hop_dong_cua_toi.html` |
| Smart Room dashboard | `/smart-room/` | `core.views_smart_room.smart_room_dashboard` | `Phong.so_nguoi_dang_o`, `eligible_permissions` gián tiếp qua thống kê quyền | `Phong`, `FaceProfile`, `QuyenRaVao`, `LichSuRaVao` | `templates/core/smart_room_dashboard.html`, `static/css/smart_room.css` |
| Mô phỏng quyền ra vào | `/smart-room/access-control/` | `core.views_smart_room.smart_access_control` | `core.quy_tac_nghiep_vu.eligible_permissions`, `_quyen_co_hop_dong_hien_tai` | `Phong`, `NguoiThue`, `NguoiOCungPhong`, `FaceProfile`, `QuyenRaVao`, `HopDong` | `templates/core/smart_access_control.html`, `static/css/smart_room_operations.css` |
| Hồ sơ Face ID | `/smart-room/face-profile/`, `/smart-room/face-profile/<id>/` | `quan_ly_face_profile`, `chi_tiet_face_profile`, `tao_face_profile`, `xu_ly_face_profile` | `_smart_room_hop_dong_hop_le_cua_face_profile`, `_smart_room_user_co_quyen_voi_face_profile`, `face_profile_media` | `FaceProfile`, `NguoiThue`, `NguoiOCungPhong`, `HopDong`, `QuyenRaVao` | `templates/core/quan_ly_face_profile.html`, `templates/core/chi_tiet_face_profile.html`, `templates/core/tao_face_profile.html`, `static/css/tenant/chi_tiet_face_profile.css` |
| Đăng ký/xác thực Face ID | `/smart-room/face-profile/<id>/dang-ky/`, `/smart-room/face-id/`, `/smart-room/face-id/xac-thuc/` | `face_id_dang_ky`, `trang_xac_thuc_face_id`, `face_id_xac_thuc` | `_face_*`, `_smart_room_dong_bo_quyen_sau_dang_ky`, `eligible_permissions`, `nguoi_thue_duoc_xac_thuc_cua` | `FaceProfile`, `QuyenRaVao`, `LichSuRaVao`, `HopDong`, `Phong` | `templates/core/xac_thuc_face_id.html`, `templates/core/chi_tiet_face_profile.html` |
| Quyền ra vào | `/smart-room/quyen-ra-vao/`, `/smart-room/quyen-ra-vao/<id>/` | `quan_ly_quyen_ra_vao`, `tao_quyen_ra_vao`, `chi_tiet_quyen_ra_vao`, `xu_ly_quyen_ra_vao` | `permission_binding_is_valid`, `eligible_permissions` | `QuyenRaVao`, `Phong`, `NguoiThue`, `NguoiOCungPhong`, `HopDong` | `templates/core/quan_ly_quyen_ra_vao.html`, `templates/core/tao_quyen_ra_vao.html`, `templates/core/chi_tiet_quyen_ra_vao.html` |
| Lịch sử ra vào | `/smart-room/lich-su-ra-vao/`, `/smart-room/lich-su-ra-vao/<id>/` | `quan_ly_lich_su_ra_vao`, `tao_lich_su_ra_vao`, `chi_tiet_lich_su_ra_vao`, `xu_ly_lich_su_ra_vao` | kiểm tra hợp đồng/phòng theo thời điểm sự kiện, không hard-delete log | `LichSuRaVao`, `QuyenRaVao`, `Phong`, `NguoiThue`, `NguoiOCungPhong` | `templates/core/quan_ly_lich_su_ra_vao.html`, `templates/core/tao_lich_su_ra_vao.html`, `templates/core/chi_tiet_lich_su_ra_vao.html` |

## Hợp đồng

- Nơi tính ngày kết thúc:
  - `core.dich_vu.ngay_thue.tinh_ngay_ket_thuc_theo_thang`.
  - Được gọi trong `core.views_hop_dong.tao_hop_dong` và `core.dich_vu.hop_dong.confirm_deposit_and_create_contract`.
- Nơi tính số ngày còn lại:
  - `core.views_hop_dong.cap_nhat_trang_thai_hop_dong`: `(hop_dong.ngay_ket_thuc - hom_nay).days`, dùng để chuyển `sap_het_han`.
  - Template hợp đồng dùng ngày bắt đầu/kết thúc hiện có để hiển thị, không tự thay đổi nghiệp vụ.
- Nơi cập nhật trạng thái hợp đồng/phòng:
  - `core.views_hop_dong.cap_nhat_trang_thai_hop_dong` cập nhật `HopDong.trang_thai`, người ở cùng, quyền ra vào khi hết hạn/hủy.
  - `core.views_hop_dong.cap_nhat_trang_thai_phong_theo_hop_dong` gọi `Phong.dong_bo_trang_thai`.
  - `Phong.trang_thai_nghiep_vu` và `Phong.dong_bo_trang_thai` là nguồn đồng bộ trạng thái phòng.

## Quy tắc lưu trú Phase 1

- `NguoiThue.trang_thai_luu_tru` là trạng thái lưu trú riêng, không thay thế trạng thái hợp đồng hoặc tài khoản.
- `core.dich_vu.luu_tru` định nghĩa quy tắc:
  - Hợp đồng hiệu lực mặc định là `Đang ở`.
  - `Tạm vắng` không khóa tài khoản và không tự thu hồi quyền.
  - `Đã trả phòng` hoặc quyền gắn hợp đồng đã kết thúc/hủy thì Face ID không được xác thực mở cửa.
  - Tài khoản người thuê không bị xóa/khóa tự động.

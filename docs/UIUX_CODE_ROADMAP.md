# UI/UX Code Roadmap - NDT MOTEL
Tài liệu này theo dõi các màn hình đang render thật và bằng chứng nghiệm thu theo từng chặng. Chặng 2C chỉ hoàn tất hai màn User `/hoa-don-cua-toi/` và `/hoa-don-cua-toi/<id>/`; không đánh dấu màn thanh toán hoặc màn Admin.
## Bảng route UI/UX
| Nhóm chức năng | Route | View | Template | CSS/JS | Hành động chính | Vấn đề bố cục/nút | Ưu tiên | Trạng thái |
|---|---|---|---|---|---|---|---|---|
| Public/Tìm phòng | `/` | `core.views_quan_tri.home` | `templates/core/home.html` | `static/css/style.css`, `static/js/ui-system.js` | Vào trang chủ, đi tới tìm phòng/đăng nhập | Cần kiểm sau vì dùng chung base lớn | Cao | Chưa làm |
| Public/Tìm phòng | `/phong/` | `core.views_phong.danh_sach_phong` | `templates/core/danh_sach_phong.html` | Foundation V1, `room_management.css` liên quan card phòng | Lọc, xem chi tiết, vào đặt phòng | Đã có foundation nhưng chưa audit lại toàn bộ trong chặng này | Cao | Chưa làm |
| Public/User/Admin - Chi tiết phòng | `/phong/<id>/` | `core.views_phong.chi_tiet_phong` | `templates/core/chi_tiet_phong.html` | `static/css/room_detail.css`, `static/js/room_detail.js`, Foundation V1 button/badge | Xem ảnh, thông số, giá, cơ sở; User/khách đặt phòng; Admin sửa phòng | Baseline cũ lãng phí chiều ngang, nội dung nhỏ/rời rạc, Admin thấy hành động đặt phòng không phù hợp | Cao | Đã làm Chặng 1 |
| User - Đặt phòng | `/phong/<id>/dat/` | `core.views_dat_phong.dat_phong` | `templates/core/tenant/booking/create.html` | `static/css/tenant/booking.css`, `static/js/tenant/booking.js` | Gửi yêu cầu đặt phòng, người đi cùng, đồng ý điều khoản | Template có nhiều dòng dồn, cần tách tiếp ở chặng sau | Cao | Chưa làm |
| User - Đặt phòng của tôi | `/dat-phong-cua-toi/` | `core.views_dat_phong.dat_phong_cua_toi` | `templates/core/tenant/booking/list.html` | `static/css/tenant/booking.css` | Xem/lọc danh sách đặt phòng | Đã audit list nhiều mục/rỗng, quyền khách/Admin, trạng thái cọc và CTA thanh toán/xem chi tiết | Cao | Đã làm Chặng 2A |
| User - Chi tiết đặt phòng | `/dat-phong-cua-toi/<id>/` | `core.views_dat_phong.chi_tiet_dat_phong_cua_toi` | `templates/core/tenant/booking/detail.html` | `static/css/tenant/booking.css` | Xem trạng thái, thanh toán cọc, hủy khi được phép | Đã tách bố cục, thêm timeline quy trình, kiểm nút thanh toán/hủy theo trạng thái thật | Cao | Đã làm Chặng 2A |
| User - Thanh toán cọc | `/dat-phong-cua-toi/<id>/thanh-toan-coc/` | `core.views_dat_phong.thanh_toan_coc_cua_toi` | `templates/core/tenant/booking/deposit_payment.html` | `static/css/tenant/booking.css` | Xem QR, báo đã chuyển khoản | Cần kiểm trạng thái/nút theo từng cọc | Cao | Chưa làm |
| Admin - Dashboard | `/dashboard-admin/` | `core.views_quan_tri.dashboard_admin` | `templates/core/dashboard_admin.html` | `static/css/admin_dashboard.css` | Xem tổng quan phòng, đặt phòng, hóa đơn, sửa chữa | Đã có module trước nhưng chưa thuộc chặng này | Cao | Chưa làm |
| Admin - Quản lý phòng | `/quan-ly-phong/`, `/quan-ly-phong/tao/`, `/quan-ly-phong/<id>/sua/` | `core.views_phong.quan_ly_phong`, `tao_phong`, `sua_phong` | `quan_ly_phong.html`, `tao_phong.html`, `sua_phong.html` | `static/css/room_management.css`, inline JS trong form | Thêm/sửa/xóa phòng, upload gallery | Đã audit đủ danh sách, tạo và sửa ở 4 viewport; không ghi nhận lỗi tự động hoặc lỗi nhìn thấy sau khi kiểm tra ảnh | Cao | Đã audit Foundation V2 Module 03 |
| Admin - Quản lý đặt phòng | `/quan-ly-dat-phong/`, `/quan-ly-dat-phong/<id>/` | `core.views_quan_tri_dat_phong.*` | `quan_ly_dat_phong.html`, `chi_tiet_dat_phong.html` | `static/css/admin_booking.css`, `static/js/admin_booking.js` | Đối soát cọc, xác nhận/từ chối yêu cầu | Cần kiểm rõ trạng thái và hành động chính | Cao | Chưa làm |
| Admin/User - Hợp đồng | `/quan-ly-hop-dong/`, `/hop-dong-cua-toi/` | `core.views_hop_dong.*` | `quan_ly_hop_dong.html`, `chi_tiet_hop_dong.html`, `hop_dong_cua_toi.html`, `chi_tiet_hop_dong_cua_toi.html` | `static/css/contract_management.css`, `static/js/contract_management.js` | Tạo/sửa/xử lý hợp đồng, gia hạn, xuất PDF | User list/detail đã audit Chặng 2B; Admin chưa thuộc phạm vi | Cao | Đã làm User Chặng 2B |
| User - Hóa đơn của tôi | `/hoa-don-cua-toi/`, `/hoa-don-cua-toi/<id>/` | `core.views_hoa_don.hoa_don_cua_toi`, `core.views_hoa_don.chi_tiet_hoa_don_cua_toi` | `templates/core/hoa_don_cua_toi.html`, `templates/core/chi_tiet_hoa_don_cua_toi.html` | `static/css/tenant/hoa_don_cua_toi.css`, `static/css/tenant/chi_tiet_hoa_don_cua_toi.css` | Xem kỳ thu, phí, tổng tiền, trạng thái; mở luồng thanh toán/VietQR khi được phép | Đã audit danh sách nhiều/rỗng, chi tiết chưa thanh toán/chờ xác nhận/đã thanh toán, CTA và quyền User; route thanh toán chỉ được kiểm liên kết/nghiệp vụ, không thuộc màn hoàn tất | Cao | Đã làm Chặng 2C |
| User/Admin - Ở ghép | `/phong/<id>/dang-ky-ghep/`, `/hop-dong/<id>/bat-tat-ghep/`, `/yeu-cau-ghep-cua-toi/`, `/quan-ly-yeu-cau-ghep/` | `core.views_o_ghep.*` | `dang_ky_ghep_phong.html`, `yeu_cau_ghep_cua_toi.html`, `chi_tiet_yeu_cau_ghep.html` | `static/css/community.css` | Đăng ký/duyệt/từ chối ở ghép | Nhiều template dồn một dòng, cần tách | Trung bình | Chưa làm |
| User - Sửa chữa của tôi | `/yeu-cau-sua-chua-cua-toi/`, `/yeu-cau-sua-chua-cua-toi/tao/`, `/yeu-cau-sua-chua-cua-toi/<id>/` | `core.views_sua_chua.yeu_cau_sua_chua_cua_toi`, `core.views_sua_chua.tao_yeu_cau_sua_chua`, `core.views_sua_chua.chi_tiet_yeu_cau_sua_chua_cua_toi` | `yeu_cau_sua_chua_cua_toi.html`, `tao_yeu_cau_sua_chua.html`, `chi_tiet_yeu_cau_sua_chua_cua_toi.html` | `static/css/repair.css`, `static/js/repair.js` | Tạo, xem danh sách, xem chi tiết yêu cầu sửa chữa của chính User | Đã chuyển danh sách sang card, form giữ dữ liệu khi lỗi, lỗi sát trường, chống gửi lặp; Admin sửa chữa không thuộc phạm vi chặng này | Trung bình | Đã làm User Chặng 2D |
| Admin - Sửa chữa | `/quan-ly-sua-chua/`, `/quan-ly-sua-chua/<id>/`, `/tao-sua-chua/` | `core.views_sua_chua.*` | `quan_ly_sua_chua.html`, `chi_tiet_sua_chua.html`, `tao_sua_chua.html` | `static/css/repair.css` | Tiếp nhận, tạo nội bộ, xử lý yêu cầu sửa chữa | Đã redesign theo Foundation V2; giữ nguyên nghiệp vụ, URL, POST, CSRF, quyền, validation và trạng thái | Trung bình | Đã làm Foundation V2 Module 02 |
| User/Admin - Thông báo | `/thong-bao-cua-toi/`, `/thong-bao-admin/`, `/quan-ly-thong-bao/` | `core.views_thong_bao.*` | `thong_bao_cua_toi.html`, `thong_bao_admin.html`, `quan_ly_thong_bao.html` | `static/css/notification.css` | Xem/đọc/tạo/xử lý thông báo | Có nhiều dòng HTML dồn một dòng | Trung bình | Chưa làm |
| Admin/User - Face ID/Smart Room | `/smart-room/`, `/smart-room/face-profile/`, `/tai-khoan/nhan-dien-su-dung-phong/` | `core.views_smart_room.*` | `smart_room_dashboard.html`, `quan_ly_face_profile.html`, `chi_tiet_face_profile.html`, `face_id_unavailable.html` | `static/css/smart_room.css`, tenant CSS Face ID | Quản lý nhận diện, quyền ra vào, lịch sử | Module lớn, nhiều view, cần chặng riêng | Cao | Chưa làm |
Các trang trên dùng component chung của Foundation V1 qua `templates/core/base.html`, `templates/core/foundation/page_header.html`, `templates/core/foundation/empty_state.html`, `static/css/foundation/*.css`, `ndt-button`, `ndt-badge`, `ndt-surface`, `ndt-table`, `ndt-filter-bar`. Riêng workflow tenant booking dùng `templates/core/tenant/booking/base.html` và component con trong `templates/core/tenant/booking/components/`.
## Backlog dễ đọc mã
| File | Ví dụ xác minh | Vấn đề | Đề xuất |
|---|---|---|---|
| `templates/core/base.html` | Nhiều flyout/nav nằm một dòng quanh các block account/support/smart | File base quá lớn, khó dò menu theo vai trò | Tách flyout/header/sidebar thành partial sau khi có chặng riêng |
| `templates/core/tenant/booking/list.html` | Dòng option/filter và footer record dài > 400 ký tự | HTML dồn một dòng, khó review điều kiện trạng thái | Tách từng record/filter thành block nhiều dòng hoặc component |
| `templates/core/tenant/booking/detail.html` | Các section trạng thái/phòng/cọc dài > 700 ký tự | Logic hiển thị nghiệp vụ trộn nhiều trong template | Tách partial status/payment/cancel |
| `templates/core/tenant/booking/deposit_payment.html` | QR/bank panel/report form dài > 900 ký tự | Khó kiểm nút theo trạng thái thanh toán | Tách panel QR, panel ngân hàng, form báo chuyển khoản |
| `templates/core/tenant/booking/create.html` | Các bước form và companion formset có dòng dài | Logic form nhiều bước trộn trong template | Tách thêm partial cho step, giữ JS hiện có |
| `templates/core/tao_phong.html`, `templates/core/sua_phong.html` | Form field và JS preview ảnh có dòng dài | Form quản lý phòng khó bảo trì | Tách JS preview ảnh ra file tĩnh chung ở chặng quản lý phòng |
| `static/css/room_management.css` | Một số media query dài > 2500 ký tự | CSS minified thủ công một phần, khó sửa mobile | Format lại theo block, không đổi selector |
| `static/css/admin_dashboard.css`, `admin_booking.css`, `contract_management.css` | Nhiều rule dài > 180 ký tự | Khó đọc khi bảo vệ UI | Format dần theo module khi chạm tới |
| `core/views_phong.py` | File chứa list/detail/create/edit/delete phòng | Một file nhiều chức năng, nhưng nghiệp vụ liên quan chặt | Chỉ tách helper/form nếu module quản lý phòng tiếp tục lớn |
| `core/views_smart_room.py` | Nhiều view FaceProfile/quyền/lịch sử trong một file | File rất lớn, khó tìm workflow Face ID | Tách theo nhóm FaceProfile, quyền ra vào, lịch sử ở chặng Smart Room |
| `core/views_dat_phong.py` | Điều kiện đặt phòng, tạo booking, cọc, QR trong cùng file | Logic nghiệp vụ và render còn gần nhau | Đưa tạo QR/kiểm điều kiện sang service khi làm chặng booking |
## Tìm code để vấn đáp
| Chủ đề | Vị trí xác minh được | Ghi chú |
|---|---|---|
| Tổng số phòng/dashboard | `core.views_quan_tri.dashboard_admin`, template `templates/core/dashboard_admin.html` | Dashboard admin lấy số liệu live từ các model, không dùng mock |
| Danh sách/chi tiết phòng | `core.views_phong.danh_sach_phong`, `core.views_phong.chi_tiet_phong`, `core.dich_vu.gallery_phong.chuan_bi_gallery_hien_thi` | Gallery hiển thị từ ảnh riêng hoặc thư mục `media/phong_mau` |
| Sinh mã thanh toán/đặt phòng | `core/booking_identifiers.py`, `core/dich_vu/tien_coc.py`, `motel_management/cau_hinh_dat_phong.py` | Dùng cho mã yêu cầu và nội dung thanh toán cọc |
| Lưu/xác nhận thanh toán cọc | `core.views_dat_phong.thanh_toan_coc_cua_toi`, `core.views_quan_tri_dat_phong.tu_choi_thanh_toan_coc`, `xac_nhan_dat_phong_va_tao_hop_dong` | Luồng xác nhận nằm phía Admin booking |
| Đặt phòng | `core.views_dat_phong.dat_phong`, `core.dich_vu.dat_phong.create_booking`, `templates/core/tenant/booking/create.html` | User gửi yêu cầu, backend chặn Admin và phòng không hợp lệ |
| Hợp đồng | `core.views_hop_dong.hop_dong_cua_toi`, `core.views_hop_dong.chi_tiet_hop_dong_cua_toi`, `core.views_gia_han.gui_yeu_cau_gia_han`, `core.views_gia_han.huy_yeu_cau_gia_han`, `core.views_hop_dong.xuat_hop_dong_pdf`, templates `templates/core/hop_dong_cua_toi.html`, `templates/core/chi_tiet_hop_dong_cua_toi.html`, CSS `static/css/contract_management.css`, JS `static/js/contract_management.js` | Chặng 2B xác minh User list/detail, gia hạn chỉ POST khi đủ điều kiện, hủy yêu cầu chờ duyệt, PDF chỉ hợp đồng của chính người thuê hoặc Admin |
| Hóa đơn User | `core.views_hoa_don.hoa_don_cua_toi`, `core.views_hoa_don.chi_tiet_hoa_don_cua_toi`, `core.views_thanh_toan.thanh_toan_hoa_don_cua_toi`, model `core.models.HoaDon`, templates `templates/core/hoa_don_cua_toi.html`, `templates/core/chi_tiet_hoa_don_cua_toi.html`, CSS `static/css/tenant/hoa_don_cua_toi.css`, `static/css/tenant/chi_tiet_hoa_don_cua_toi.css` | User chỉ xem hóa đơn của chính mình; `chua_thanh_toan`/`qua_han` mới mở thanh toán; báo chuyển khoản chỉ sang `cho_xac_nhan`, Admin xác nhận mới sang `da_thanh_toan` |
| Thông báo | `core.views_thong_bao`, `core.dich_vu.thong_bao_dat_phong`, `core.dich_vu.thong_bao_quan_tri` | Có thông báo User và Admin |
| Face ID | `core.views_smart_room`, model `core.models.FaceProfile`, templates `quan_ly_face_profile.html`, `chi_tiet_face_profile.html`, `chi_tiet_face_profile.html` | Quản lý hồ sơ nhận diện, quyền ra vào và lịch sử |
## Bằng chứng Chặng 1
| Loại bằng chứng | Vị trí |
|---|---|
| Baseline trước sửa | `luu_tru/kiem_thu/uiux_stage_01_room_detail/before/room_detail_tenant_1440.png`, `room_detail_tenant_768.png`, `room_detail_tenant_390.png`, `results.json` |
| Ảnh sau sửa | Đã ghi tại `luu_tru/kiem_thu/uiux_stage_01_room_detail/after/room_detail_tenant_1440.png`, `room_detail_tenant_768.png`, `room_detail_tenant_390.png`, `results.json` |
| Trang được đánh dấu hoàn tất | Chỉ `/phong/<id>/` |
## Bằng chứng Chặng 2A
| Loại bằng chứng | Vị trí |
|---|---|
| Baseline trước sửa | `luu_tru/kiem_thu/uiux_stage_02a_booking/current/booking_list_many_1440.png`, `booking_list_many_1024.png`, `booking_list_many_768.png`, `booking_list_many_390.png`, `booking_list_empty_*.png`, `booking_detail_unpaid_*.png`, `booking_detail_pending_*.png`, `results.json` |
| Ảnh sau vòng nghiệm thu | `luu_tru/kiem_thu/uiux_stage_02a_booking/after_review_02/booking_list_many_1440.png`, `booking_list_many_1024.png`, `booking_list_many_768.png`, `booking_list_many_390.png`, `booking_detail_pending_1440.png`, `booking_detail_pending_1024.png`, `booking_detail_pending_768.png`, `booking_detail_pending_390.png`, `booking_detail_unpaid_1440.png`, `booking_detail_unpaid_390.png`, `results.json` |
| Trang được đánh dấu hoàn tất | Chỉ `/dat-phong-cua-toi/` và `/dat-phong-cua-toi/<id>/` |
## Bằng chứng Chặng 2B
| Loại bằng chứng | Vị trí |
|---|---|
| Baseline trước sửa | `luu_tru/kiem_thu/uiux_stage_02b_contract/before/contract_list_many_1440.png`, `contract_list_many_1024.png`, `contract_list_many_768.png`, `contract_list_many_390.png`, `contract_list_empty_*.png`, `contract_detail_active_*.png`, `contract_detail_renewable_*.png`, `contract_detail_pending_*.png`, `contract_detail_expired_*.png`, `results.json` |
| Ảnh sau sửa | `luu_tru/kiem_thu/uiux_stage_02b_contract/after/contract_list_many_1440.png`, `contract_list_many_1024.png`, `contract_list_many_768.png`, `contract_list_many_390.png`, `contract_list_empty_*.png`, `contract_detail_active_*.png`, `contract_detail_renewable_*.png`, `contract_detail_pending_*.png`, `contract_detail_expired_*.png`, `results.json` |
| Trang được đánh dấu hoàn tất | Chỉ `/hop-dong-cua-toi/` và `/hop-dong-cua-toi/<id>/` |
## Bằng chứng Chặng 2C
| Loại bằng chứng | Vị trí |
|---|---|
| Baseline trước sửa | `luu_tru/kiem_thu/uiux_stage_02c_invoice/before/invoice_list_many_*.png`, `invoice_list_empty_*.png`, `invoice_detail_unpaid_*.png`, `invoice_detail_pending_*.png`, `invoice_detail_paid_*.png`, `results.json` |
| Ảnh sau sửa | `luu_tru/kiem_thu/uiux_stage_02c_invoice/after/invoice_list_many_*.png`, `invoice_list_empty_*.png`, `invoice_detail_unpaid_*.png`, `invoice_detail_pending_*.png`, `invoice_detail_paid_*.png`, `results.json` |
| Trang được đánh dấu hoàn tất | Chỉ `/hoa-don-cua-toi/` và `/hoa-don-cua-toi/<id>/` |
## Bằng chứng Chặng 2D
| Loại bằng chứng | Vị trí |
|---|---|
| Route đã xử lý | Chỉ User: `/yeu-cau-sua-chua-cua-toi/`, `/yeu-cau-sua-chua-cua-toi/tao/`, `/yeu-cau-sua-chua-cua-toi/<id>/` |
| View/template/CSS/JS | `core/views_sua_chua.py`; `templates/core/yeu_cau_sua_chua_cua_toi.html`; `templates/core/tao_yeu_cau_sua_chua.html`; `templates/core/chi_tiet_yeu_cau_sua_chua_cua_toi.html`; `static/css/repair.css`; `static/js/repair.js` |
| Baseline trước sửa | `luu_tru/kiem_thu/uiux_stage_02d_repair/before/repair_list_many_*.png`, `repair_list_empty_*.png`, `repair_create_*.png`, `repair_detail_*.png`, `results.json` |
| Ảnh sau sửa | `luu_tru/kiem_thu/uiux_stage_02d_repair/after/repair_list_many_1440.png`, `repair_list_many_390.png`, `repair_create_1440.png`, `repair_create_390.png`, `repair_list_empty_390.png`, `repair_detail_processing_390.png`, `results.json` |
| Visual audit 4 viewport | `1440x900`, `1024x768`, `768x900`, `390x844`; 40 case PASS; status 200; không overflow; 0 broken image; không console/page error; focus-visible đạt; guest redirect `/dang-nhap/`; admin redirect `/quan-ly-sua-chua/` |
| Test đã chạy | `manage.py check`; `makemigrations --check --dry-run`; `TenantUITests.test_repair_roommate_and_payment_pages_render`; `Phase8B5TenantUIRegressionTests.test_other_tenant_cannot_view_private_repair_or_notification`; `TenantUITests.test_account_and_core_service_pages_render_shared_shell`; `RoleAccessMatrixTests.test_idor_matrix_is_symmetric_and_preserves_all_business_data`; `RoleAccessMatrixTests.test_owner_can_open_private_pages_and_pdf`; `RoleAccessMatrixTests.test_other_user_list_contexts_do_not_contain_foreign_data`; `RoleAccessMatrixTests.test_admin_cannot_use_tenant_only_business_routes_even_with_tenant_profile` |
| Test contract cũ cần backlog | `Phase8B5TenantUIRegressionTests.test_room_detail_and_booking_form_contract_render_for_tenant` vẫn fail đúng 3 assertion thiếu `name="ho_ten"`, `name="so_dien_thoai"`, `name="cccd"` ở `core/tests/test_giao_dien.py:209`; đây là contract cũ của form đặt phòng, không phải regression Chặng 2D. Nghiệp vụ hiện tại lấy identity từ hồ sơ User, không lấy từ POST; không thêm input giả/hidden để làm xanh test. |
| Trang được đánh dấu hoàn tất | Chỉ User sửa chữa: list/create/detail. Không ghi toàn bộ UI User/Admin hoàn tất. |
## Foundation V2 - Khảo sát và nguyên tắc triển khai
Foundation V2 được triển khai theo từng module, không thay đồng loạt giao diện đang chạy. Mỗi module chỉ được đánh dấu hoàn tất sau khi có ảnh BEFORE/AFTER ở `1440x900`, `1024x768`, `768x900`, `390x844`, đã mở ảnh kiểm tra bằng mắt và đã kiểm tra quyền, trạng thái, empty state, overflow, lỗi trình duyệt, ảnh hỏng và focus-visible.
| Nhóm | URL | View | Template | CSS/JS | User/Admin | Tình trạng hiện tại |
|---|---|---|---|---|---|---|
| Khám phá phòng | `/`, `/phong/`, `/phong/<id>/` | `views_quan_tri.home`, `views_phong.*` | `home.html`, `danh_sach_phong.html`, `chi_tiet_phong.html` | `style.css`, `room_detail.css`, `room_detail.js` | Public/User/Admin | Chi tiết phòng đã qua Chặng 1; home và danh sách chưa audit V2 |
| Đặt phòng User | `/phong/<id>/dat/`, `/dat-phong-cua-toi/`, `/dat-phong-cua-toi/<id>/`, route thanh toán cọc | `views_dat_phong.*` | `tenant/booking/*` | `tenant/booking.css`, `tenant/booking.js` | User | List/detail đã qua Chặng 2A; create và thanh toán cọc chưa audit V2 |
| Đặt phòng Admin | `/quan-ly-dat-phong/`, `/quan-ly-dat-phong/<id>/` và ba route POST xử lý | `views_quan_tri_dat_phong.*` | `quan_ly_dat_phong.html`, `chi_tiet_dat_phong.html` | `admin_booking.css`, `admin_booking.js`, Foundation | Admin | Ưu tiên đầu tiên của V2: bảng bị cắt ở màn hẹp, hành động xử lý nằm quá thấp |
| Phòng/cơ sở Admin | `/quan-ly-phong/*`, `/quan-ly-co-so/*` | `views_phong.*`, `views_quan_tri.*` | `quan_ly_phong.html`, form phòng, template cơ sở | `room_management.css`, JS form hiện hữu | Admin | Admin phòng đã có 12/12 case tự động PASS ở 4 viewport và đã kiểm tra ảnh thực tế; phần cơ sở riêng chưa mở rộng trong module này |
| Hợp đồng | `/hop-dong-cua-toi/*`, `/quan-ly-hop-dong/*` | `views_hop_dong.*`, `views_gia_han.*` | template hợp đồng User/Admin | `contract_management.css/js` | User/Admin | User đã qua Chặng 2B; Admin chưa audit V2 |
| Hóa đơn/thanh toán | `/hoa-don-cua-toi/*`, `/quan-ly-hoa-don/*` | `views_hoa_don.*`, `views_thanh_toan.*` | template hóa đơn User/Admin | CSS hóa đơn tenant/admin | User/Admin | User list/detail đã qua Chặng 2C; thanh toán và Admin chưa audit V2 |
| Sửa chữa | `/yeu-cau-sua-chua-cua-toi/*`, `/quan-ly-sua-chua/*`, `/tao-sua-chua/` | `views_sua_chua.*` | template sửa chữa User/Admin | `repair.css`, `repair.js` | User/Admin | User đã qua Chặng 2D; Admin đã hoàn tất Foundation V2 Module 02 |
| Ở ghép/người ở cùng | route `dang-ky-ghep`, `yeu-cau-ghep-cua-toi`, `quan-ly-yeu-cau-ghep`, `quan-ly-nguoi-o-cung` | `views_o_ghep.*`, `views_quan_tri.*` | template ở ghép/người ở cùng | `community.css` | User/Admin | Trạng thái và form xử lý còn dàn đều; chưa audit V2 |
| Thông báo | `/thong-bao-cua-toi/`, `/thong-bao-admin/`, `/quan-ly-thong-bao/*` | `views_thong_bao.*` | template thông báo User/Admin | `notification.css` | User/Admin | Bộ lọc và thống kê chiếm nhiều chiều cao trên mobile; chưa audit V2 |
| Smart Room/Face ID | `/smart-room/*`, `/tai-khoan/nhan-dien-su-dung-phong/` | `views_smart_room.*` | dashboard, Face profile, quyền và lịch sử ra vào | `smart_room.css`, CSS/JS Face ID | User/Admin | Module lớn, nhiều màn và trạng thái; cần một chặng riêng sau khi V2 được kiểm chứng |
| Tài khoản/xác thực | `/tai-khoan/`, cập nhật hồ sơ, đổi mật khẩu, đăng nhập/đăng ký | `views_dang_nhap.*`, `views_quan_tri.*` | template tài khoản/xác thực | `account.css`, CSS auth dùng chung | User/Admin | Đã có audit cũ; chưa đối chiếu đầy đủ theo V2 |
| Dashboard/nhật ký/chính sách | `/dashboard-admin/`, route nhật ký, route chính sách hỗ trợ | `views_quan_tri.*`, `views_nhat_ky.*` | dashboard, nhật ký, chính sách | CSS module tương ứng | User/Admin | Nhiều vùng số liệu và bảng; chưa audit V2 |
### Cấu trúc và thứ bậc V2
1. Trang đi theo thứ tự breadcrumb, tiêu đề và mô tả, hành động chính, vùng tóm tắt quan trọng, nội dung chính, bước tiếp theo.
2. Tiêu đề, số liệu và trạng thái có cấp độ rõ; label đứng cạnh ngữ cảnh; nội dung phụ nhẹ hơn; lỗi và cảnh báo có tương phản và biểu đạt bằng cả màu lẫn chữ.
3. Nút chính có màu nổi bật; nút phụ có border; nút nguy hiểm dùng màu cảnh báo. Icon-only phải có nền, border, tooltip và `aria-label`. Mọi nút có hover, focus-visible, disabled và loading.
4. Trạng thái dùng badge/pill có text rõ, không truyền nghĩa chỉ bằng màu.
5. Mọi ngày giờ nghiệp vụ có nhãn cụ thể như “Ngày gửi”, “Cập nhật lúc”, “Hạn thanh toán”, “Thời gian xử lý”.
6. Desktop tận dụng chiều ngang; tablet đổi grid theo nội dung; mobile một cột. Bảng nhiều cột phải chuyển thành list/card nếu người dùng cần đọc và thao tác, không ép cuộn ngang.
7. Card chỉ nhóm một đối tượng, một quyết định hoặc một cụm thông tin có quan hệ; section và khoảng trắng không mặc định biến thành card.
### Module thí điểm V2
Chọn **Admin - Quản lý đặt phòng** làm module đầu tiên. Ảnh baseline cho thấy bảng 8 cột mất trạng thái và thao tác tại `1024`, `768` và `390`; trang chi tiết đặt toàn bộ quyết định sau hồ sơ dài, đặc biệt bất lợi trên mobile. Module này kiểm chứng được page header, summary, status, ngày giờ, responsive list và action hierarchy mà không cần thay đổi URL, field POST, CSRF, quyền, validation hay trạng thái nghiệp vụ. Phạm vi chỉ gồm hai màn GET và giao diện của ba form POST hiện hữu; không mở rộng sang module thứ hai.
## Bằng chứng Foundation V2 - Module 02 Admin sửa chữa
| Loại bằng chứng | Kết quả |
|---|---|
| Phạm vi | Chỉ Admin sửa chữa: danh sách, trạng thái rỗng/bộ lọc, tạo mới, chi tiết nhiều trạng thái và form cập nhật gắn với chi tiết |
| Route / view | `/quan-ly-sua-chua/`, `/quan-ly-sua-chua/<id>/`, `/tao-sua-chua/`; giữ nguyên view, URL, quyền, validation, trạng thái và POST contract |
| Template / CSS / JS | `templates/core/quan_ly_sua_chua.html`; `templates/core/chi_tiet_sua_chua.html`; `templates/core/tao_sua_chua.html`; `static/css/repair.css`; không sửa User sửa chữa |
| BEFORE | `luu_tru/kiem_thu/foundation_v2_admin_repair/before/` với list nhiều yêu cầu, empty state, create và detail nhiều trạng thái ở đủ `1440x900`, `1024x768`, `768x900`, `390x844` |
| Lỗi nhìn thấy ở BEFORE | Bảng ngang nhiều cột làm nội dung trạng thái, chi phí và thao tác bị khuất trên mobile; tiêu đề/ngày/nút bị bẻ chữ; trạng thái chưa là trung tâm; action detail nằm thấp; form chưa thể hiện lỗi sát field |
| Foundation V2 đã áp dụng | Danh sách chuyển sang task cards responsive; status, phòng, vấn đề, mức độ, ngày giờ và bước tiếp theo được ưu tiên; action chính đặt gần vùng status; detail có hierarchy rõ; form tạo/cập nhật có label, lỗi và vùng hành động phân cấp; mobile không cần cuộn ngang |
| AFTER | `luu_tru/kiem_thu/foundation_v2_admin_repair/after/` với list nhiều/rỗng, create và detail các trạng thái `Mới`, `Đang xử lý`, `Chờ thay thế`, `Hoàn thành`, `Từ chối` ở đủ bốn viewport |
| Visual audit | Harness `core.tests.visual_foundation_v2_admin_repair` PASS; status 200; không overflow; không ảnh hỏng; không console/page error; guest, User thường, staff Admin và superuser không is_staff được kiểm tra đúng contract |
| Kiểm tra code | `manage.py check` PASS; `makemigrations --check --dry-run` PASS |
| Test liên quan | 6/6 test Admin/User/quyền sửa chữa PASS |
| Lỗi test ngoài phạm vi | Bộ test rộng 53 test có 50 PASS và 3 FAIL tại contract cũ của form đặt phòng User (`ho_ten`, `so_dien_thoai`, `cccd`); không sửa trong Module 02 vì không thuộc Admin sửa chữa |
| Trạng thái hoàn tất | Hoàn tất Foundation V2 Module 02 Admin sửa chữa; không đánh dấu toàn bộ Foundation V2 hoàn tất |
| Module tiếp theo | Chỉ chuyển sang module khác sau khi người dùng xác nhận; không mở rộng trong Module 02 |
## Bằng chứng Foundation V2 - Module 01 Admin đặt phòng
| Loại bằng chứng | Kết quả |
|---|---|
| Phạm vi | Chỉ `/quan-ly-dat-phong/`, `/quan-ly-dat-phong/<id>/` và phần hiển thị của các action POST đã tồn tại |
| Route / view | `motel_management/urls.py`; `core.views_quan_tri_dat_phong.quan_ly_dat_phong`; `core.views_quan_tri_dat_phong.chi_tiet_dat_phong`; ba view POST xác nhận cọc, từ chối cọc và từ chối booking; workflow cũ `xu_ly_dat_phong` vẫn giữ nguyên |
| Template / CSS / JS | `templates/core/quan_ly_dat_phong.html`; `templates/core/chi_tiet_dat_phong.html`; `static/css/foundation/v2.css`; `static/css/admin_booking.css`; `static/js/admin_booking.js` |
| BEFORE | `luu_tru/kiem_thu/foundation_v2_admin_booking/before/booking_list_*.png`; `booking_detail_pending_*.png` tại đủ `1440x900`, `1024x768`, `768x900`, `390x844` |
| Lỗi nhìn thấy ở BEFORE | Bảng 8 cột bị cắt tại 1024/768/390 nên trạng thái và thao tác biến mất; nhãn ngày không nhất quán; trang chi tiết dài và hành động quyết định nằm dưới toàn bộ hồ sơ; ba action cùng độ nặng thị giác |
| Foundation V2 đã áp dụng | Header rõ cấp độ; summary số liệu; list công việc thay bảng ngang; badge có text; mọi ngày giờ có nhãn; “Bước tiếp theo” và CTA chính nổi bật; action panel chuyển lên đầu; thao tác từ chối nằm trong vùng mở có label sát field; tablet/mobile đổi grid theo chiều rộng thực |
| AFTER chính | `luu_tru/kiem_thu/foundation_v2_admin_booking/after/booking_list_1440.png`, `booking_list_1024.png`, `booking_list_768.png`, `booking_list_390.png`; `booking_detail_pending_1440.png`, `booking_detail_pending_1024.png`, `booking_detail_pending_768.png`, `booking_detail_pending_390.png` |
| Trạng thái bổ sung | `after/booking_detail_waiting_390.png`; `after/booking_list_empty_390.png` |
| Visual audit | 10/10 case PASS trong `after/results.json`: HTTP 200, không overflow, 0 broken image, không console/page error, control đều có label, focus-visible đạt. Guest chuyển tới đăng nhập; User thường chuyển về tài khoản; Admin xem được hai màn |
| Kiểm tra code | `manage.py check` PASS; `makemigrations --check --dry-run` PASS; `AdminBookingPaymentUITests` 6/6 PASS; visual test PASS |
| Lỗi test ngoài phạm vi | Lần chạy rộng 29 test có 27 PASS và 2 ERROR cùng nguyên nhân tại route Admin sửa chữa: `core/views_sua_chua.py:580` tham chiếu `repair_errors` chưa được định nghĩa. Không sửa ở chặng này vì thuộc module tiếp theo |
| Trạng thái hoàn tất | Chỉ module Admin đặt phòng list/detail. Không đánh dấu toàn bộ Foundation V2 hoặc UI User/Admin hoàn tất |
| Module tiếp theo đề xuất | Chưa chốt trong tài liệu này; chỉ bắt đầu module tiếp theo sau khi kiểm tra phạm vi, contract và lập baseline riêng |
## Bằng chứng Foundation V2 - Module 03 Admin quản lý phòng
| Loại bằng chứng | Kết quả |
|---|---|
| Phạm vi | Chỉ danh sách phòng, tạo phòng và sửa phòng của Admin; không mở rộng sang User/public phòng hoặc quản lý cơ sở riêng |
| Route / view | `/quan-ly-phong/`, `/quan-ly-phong/tao/`, `/quan-ly-phong/<id>/sua/`; giữ nguyên URL, quyền, validation, field POST, CSRF và nghiệp vụ |
| Visual audit | 12/12 case Admin PASS: danh sách 4 viewport, tạo phòng 4 viewport, sửa phòng 4 viewport |
| Viewport | `1440x900`, `1024x768`, `768x900`, `390x844` |
| Kiểm tra tự động | HTTP 200; không overflow; 0 ảnh hỏng; không lỗi trình duyệt; không thiếu label/action; không bad href; không raw enum; không mojibake; focus-visible PASS |
| Ảnh bằng chứng | `luu_tru/kiem_thu/module_11/visual_qa/m01_admin_room_list_*.png`; `m01_admin_room_create_*.png`; `m01_admin_room_edit_*.png`; kết quả tại `luu_tru/kiem_thu/module_11/visual_qa/results.json` |
| Trạng thái | Đã audit Foundation V2 Module 03; không redesign lại phần đã có bằng chứng PASS |
| Lưu ý phạm vi | Quản lý cơ sở riêng và các thay đổi giao diện mới chỉ được mở khi có contract và baseline riêng |

## POST-P6 — Admin Facilities

Tên chặng chính thức là **POST-P6 — Admin Facilities**. Roadmap chưa định nghĩa P6K, vì vậy chặng này không dùng hoặc suy diễn nhãn P6K.

### Boundary

| Route | View | Render/action | Phạm vi được phép |
|---|---|---|---|
| `/quan-ly-co-so/` | `core.views_quan_tri.quan_ly_co_so` | `core/quan_ly_co_so.html` | GET Admin, query `q`, các số đếm phòng đã annotate |
| `/quan-ly-co-so/tao/` | `core.views_quan_tri.tao_co_so` | `core/tao_co_so.html` và create POST | Giữ nguyên tên field, validation, CSRF, create và redirect |
| `/quan-ly-co-so/<id>/` | `core.views_quan_tri.chi_tiet_co_so` | `core/chi_tiet_co_so.html` | GET Admin, hồ sơ cơ sở và danh sách phòng liên quan |
| `/quan-ly-co-so/<id>/xu-ly/` | `core.views_quan_tri.xu_ly_co_so` | action-only POST | Giữ nguyên `xoa`, `hoat_dong`, `tam_ngung`, `dong_cua`, `cap_nhat` và side effect hiện có |

Phần sở hữu giao diện chỉ gồm ba template trên, `static/css/admin_facilities_post_p6.css`, `static/js/admin_facilities_post_p6.js`, allowlist Foundation P5 và test/artifact riêng của chặng. Cả ba render context opt-in bằng `.ndt-f5`; chỉ detail nạp `.ndt-f5-dialog` qua asset P5. Foundation P5 không được nạp toàn website.

### Loại trừ và contract đóng băng

Policy, Audit Log, Public UI, shared sidebar/base shell và toàn bộ module P1–P6J nằm ngoài boundary. Không đổi URL, view contract, model, migration, query, quyền, CSRF, validation, POST payload, redirect hay nghiệp vụ; không sửa live database. `room_management.css` vẫn thuộc các consumer khác dù Admin Facilities ngừng nạp asset này.

Create giữ các field `ten_co_so`, `dia_chi`, `quan`, `so_tang`, `so_phong`, `trang_thai`, `so_dien_thoai`, `email`, `nguoi_quan_ly`, `sdt_quan_ly`, `tien_ich_chung`, `mo_ta`. Update giữ `hanh_dong=cap_nhat` và các field mà action hiện có chấp nhận. Action trạng thái/xóa giữ `hanh_dong=hoat_dong|tam_ngung|dong_cua|xoa`.

### Acceptance gate và kết luận

Chặng chỉ PASS khi đồng thời đạt: contract route/view/template/form/action và quyền Admin; P5 allowlist/isolation; không còn inline style, Foundation V1, `room_management.css`, legacy dialog hoặc native confirmation trong ba template; list/create/detail cùng empty/validation/edit/dialog/action state được kiểm ở 1440, 1280, 768 và 390px; không overflow, control quá nhỏ, lỗi console/network, ảnh hỏng hoặc CSS rò; dialog đạt focus, Escape, backdrop, ARIA và chống submit lặp; `manage.py check`, migration dry-run và các test focused liên quan đều đạt trên database `test_ndt_motel` cô lập.

Kết luận là **BLOCKED** nếu thiếu bất kỳ evidence bắt buộc nào, test có failure mới chưa phân loại bằng so sánh, hoặc cần sửa view/URL/model/migration/query/permission/nghiệp vụ ngoài boundary. Chỉ ghi **PASS** sau khi artifact AFTER mới chứa đủ lệnh, số pass/fail, database handshake, ảnh đã mở kiểm tra bằng mắt và Git delta riêng.

Sau khi POST-P6 — Admin Facilities hoàn tất, bước kế tiếp chỉ được chọn từ `luu_tru/kiem_thu/post_p6_final_audit_20261009/debt_inventory.md`; roadmap không tự động mở hoặc triển khai scope tiếp theo.

## POST-P6 — Admin Policies

Tên chặng chính thức là **POST-P6 — Admin Policies**. Chặng được chọn từ debt inventory sau khi Admin Facilities đã PASS; không suy diễn nhãn P6K.

### Nguồn chọn và boundary

| Route | View | Render/action | Contract đóng băng |
|---|---|---|---|
| `/quan-ly-chinh-sach/` | `core.views_chinh_sach.quan_ly_chinh_sach` | `core/quan_ly_chinh_sach.html` | GET Admin; query `q`; thứ tự `-ngay_tao` |
| `/quan-ly-chinh-sach/tao/` | `core.views_chinh_sach.tao_chinh_sach` | `core/tao_chinh_sach.html` và create POST | Giữ field, validation, CSRF, create, message và redirect |
| `/quan-ly-chinh-sach/<id>/` | `core.views_chinh_sach.chi_tiet_chinh_sach` | `core/chi_tiet_chinh_sach.html` | GET Admin; 404 cho id không tồn tại |
| `/quan-ly-chinh-sach/<id>/xu-ly/` | `core.views_chinh_sach.xu_ly_chinh_sach` | action-only | Giữ `bat`, `tat`, `xoa`, `cap_nhat`, message, redirect và side effect hiện có |

Ba render context opt-in Foundation P5 bằng `.ndt-f5.ndt-admin-policies`; CSS nằm riêng tại `static/css/admin_policies_post_p6.css`. Chỉ detail nạp `.ndt-f5-dialog`, `foundation/p5-dialog.js` và `admin_policies_post_p6.js` để thay hai native confirmation của thao tác tắt/xóa. Foundation P5 không được nạp toàn site.

### Loại trừ và quyền

Public Support policy `/chinh-sach-ho-tro/`, template `core/chinh_sach_ho_tro.html`, Admin Audit Log, Public Discovery/Support, shared sidebar/base shell và P1–P6J nằm ngoài boundary. Guest chuyển tới đăng nhập; tenant chuyển về tài khoản; staff và superuser có quyền Admin. Không đổi URL, view, model, migration, query, permission, POST payload, CSRF, validation, redirect, message hoặc nghiệp vụ; không ghi live database.

Create giữ `ten_chinh_sach`, `doi_tuong`, `doi_tuong_khac`, `loai_ho_tro`, `gia_tri_ho_tro`, `ngan_sach`, `so_luong_nguoi_duoc_ap_dung`, `ngay_bat_dau`, `ngay_ket_thuc`, `dieu_kien`, `trang_thai`, `mo_ta`. Update giữ `hanh_dong=cap_nhat` cùng các field trên; action trạng thái/xóa giữ `hanh_dong=bat|tat|xoa`.

### Acceptance gate và trạng thái

Chặng chỉ PASS khi đồng thời đạt route/view/template/form/action và quyền; P5 allowlist/isolation; không còn inline style hoặc native confirmation trong ba template; list/create/detail cùng empty/validation/edit/dialog/action được kiểm tại 1440, 1280, 768 và 390px; không overflow, control quá nhỏ, lỗi console/network, ảnh hỏng hoặc CSS rò; dialog đạt focus, Escape, backdrop, ARIA và chống submit lặp; `manage.py check`, migration dry-run và focused tests đạt trên `test_ndt_motel` cô lập; ảnh AFTER được mở kiểm tra bằng mắt; test DB được teardown và MySQL/live DB giữ nguyên.

Trạng thái: **PASS — POST-P6 Admin Policies**. Ba render context đã P5-owned và cô lập; contract/permission/functional/static/migration/browser gates đều xanh; ảnh AFTER đã được mở kiểm tra bằng mắt; action chạy trên `test_ndt_motel` và test DB đã teardown. Sau checkpoint, hạng mục kế tiếp theo debt inventory là Admin Audit Log nhưng chưa được triển khai trong chặng này.

## POST-P6 — Admin Audit Log

Tên chặng chính thức là **POST-P6 — Admin Audit Log**. Chặng được chọn từ `post_p6_final_audit_20261009/debt_inventory.md` và checkpoint Admin Policies. Source xác nhận đúng hai màn Admin chỉ đọc; không có action endpoint. Matrix audit cũ ghi nhầm template detail là `core/chi_tiet_nhat_ky.html`; source thực tế render `core/chi_tiet_nhat_ky_thao_tac.html` và file tên ngắn không tồn tại.

### Boundary và contract

| Route | View | Render | Contract đóng băng |
|---|---|---|---|
| `/nhat-ky-thao-tac/` | `core.views_nhat_ky.nhat_ky_thao_tac` | `core/nhat_ky_thao_tac.html` | GET Admin; ordering `-thoi_diem`; 20/page; giữ `q`, `module`, `hanh_dong`, `nguoi_thuc_hien`, `tu_ngay`, `den_ngay`, thống kê và query string phân trang |
| `/nhat-ky-thao-tac/<id>/` | `core.views_nhat_ky.chi_tiet_nhat_ky_thao_tac` | `core/chi_tiet_nhat_ky_thao_tac.html` | GET Admin; `select_related("nguoi_thuc_hien")`; context `log`; 404 cho id không tồn tại |

Guest chuyển tới đăng nhập; authenticated non-Admin chuyển về `home` với message hiện có; staff và superuser được xem. Hai context là read-only: không POST, payload, CSRF form, validation/action state, mutation hoặc side effect. Không đổi URL, view, model, migration, query, permission, ordering, pagination hay database behavior.

Hai template opt-in Foundation P5 qua `.ndt-f5.ndt-admin-audit-log`, chỉ nạp `foundation/p5.css` và `admin_audit_log_post_p6.css`. Không có dialog và không tạo module JS. List dùng table toàn chiều rộng trên desktop, card có nhãn trên tablet/mobile; detail nhóm metadata, nội dung và JSON trước–sau; empty/no-result, filter và pagination giữ đúng state source hỗ trợ.

Admin Facilities, Admin Policies, Public Discovery/Support, shared sidebar/base shell, Smart Room access history, Django admin, audit-record producers và P1–P6J nằm ngoài boundary.

### Gate và kết luận

Snapshot BEFORE mới tại `luu_tru/ban_sao_luu/admin_audit_log_post_p6_20261010_before/` đạt 11/11 SHA-256. Dedicated contract/P5 cùng integration trực tiếp đạt 17/17; browser harness đạt 1/1 với list/detail tại 1440, 1280, 768, 390px và các state empty/no-result/filter/pagination/detail-data; không overflow, console/network error, ảnh hỏng, control thiếu nhãn/nhỏ, dialog/JS ngoài contract hoặc CSS leakage. `manage.py check`, migration dry-run, compile và diff whitespace gate đều PASS; ảnh BEFORE/AFTER đại diện đã được mở kiểm tra; Django teardown `test_ndt_motel`; live `ndt_motel` không bị ghi.

Trạng thái: **PASS — POST-P6 Admin Audit Log**. Hạng mục kế tiếp trong kế hoạch residual là **Public Discovery/Support**, nhưng chưa được mở hoặc triển khai trong chặng này.

## POST-P6 — Admin Invoice Header Contrast Regression Hotfix

**PASS.** Hai URL `/quan-ly-hoa-don/` và `/quan-ly-hoa-don/<id>/` bị regression do xung đột ownership/cascade giữa P5/P6D với rule `.invoice-page-header` trong `ui-system.css` và override màu legacy của invoice. Fix được scope trong namespace Admin Invoice; bằng chứng tại `luu_tru/kiem_thu/admin_invoice_header_contrast_hotfix_20261010/`. Kết luận Admin Audit Log giữ nguyên; Public Discovery/Support chưa được mở.

## POST-P6 — Shared Release Hardening

Boundary này được chủ dự án phê duyệt ngày 2026-10-12 sau khi `POST-P6 — Public Discovery/Support` đã PASS. Shared owner gồm base shell/navigation, shared fixed-help component, các CSS/JS dùng chung tương ứng và favicon/static media do base shell nạp. Các consumer nghiệp vụ đã PASS chỉ được dùng để kiểm tra regression; không redesign hoặc mở lại business logic của chúng.

Phạm vi khóa gồm: navigation đúng Guest/Tenant/Admin và active route; sidebar/flyout đóng mở, keyboard và responsive; fixed-help không che nội dung/action/dialog/toast/pagination/mobile navigation; favicon và public shared media không tạo request lỗi; landmark, heading, accessible name/label, focus-visible, contrast và hit target của shared control; chỉ xử lý performance khi có bằng chứng request lỗi, request thừa, asset trùng hoặc render-blocking. Không đổi URL, model, migration, permission, private-media architecture hoặc nghiệp vụ; không sửa FaceProfile mutation-on-GET và không mở Account/Auth hardening.

Acceptance matrix và artifact thuộc `luu_tru/kiem_thu/shared_release_hardening_post_p6_20261012/`. Ma trận tối thiểu bao phủ Guest `/`, Tenant `/tai-khoan/`, Admin `/dashboard-admin/` tại desktop 1440px và mobile 390px; thêm consumer có dialog/toast/pagination khi kiểm tra overlap. PASS yêu cầu role navigation không lộ link trái quyền, route active đúng, keyboard/focus/name đạt, không horizontal overflow/overlap/broken shared media/console error/network failure mới, không private leakage, focused và regression phù hợp đạt hoặc failure được phân loại bằng baseline, static gates đạt, ảnh browser được mở xem, test DB cô lập được teardown và live DB không bị ghi.

Trạng thái: **PASS — SHARED RELEASE HARDENING**. Role navigation, active state, flyout/drawer keyboard-focus contract, skip link, fixed-help placement, shared media/static request và ma trận browser đại diện đều đạt; 30 ảnh cuối đã được mở kiểm tra bằng mắt; test database cô lập đã teardown và live database không bị ghi. Dừng tại checkpoint của boundary này; không tự mở boundary kế tiếp.

## POST-P6 — Backlog Reconciliation and Roadmap Refresh

Trạng thái: **PASS — documentation/reconciliation only (2026-10-12)**. Note phát triển ngày 10/10/2026 đã được đối chiếu lại với source, migration `0024`–`0027`, test và checkpoint mới hơn. Ma trận chuẩn hóa tại `luu_tru/kiem_thu/post_p6_backlog_reconciliation_20261012/backlog_matrix.md` là nguồn điều hướng hiện hành; note gốc và checkpoint lịch sử không bị sửa.

- Tổng 55 target được giữ dấu vết: `21 DONE`, `9 PARTIAL`, `6 PENDING`, `4 DEFERRED`, `6 CONFLICT/NEEDS PRODUCT DECISION`, `9 DUPLICATE`.
- `BILL-BUG-01` là `DONE`: backend parse và tính tiền điện, hóa đơn giữ snapshot đơn giá/chỉ số, test bao phủ `3250`, `3500`, `3600`, `4150`, dấu phân cách hàng nghìn, zero, số âm và giới hạn bất hợp lý.
- Private Payment Evidence đã đóng ảnh chứng từ/đối soát thủ công; Residency Eligibility và Contract Appendix đã đóng phần điều kiện lưu trú, thu hồi quyền, cảnh báo gia hạn 2–5 ngày và lịch sử hợp đồng/người ở cùng. Không mở lại các boundary PASS này.
- Tự động hóa chu kỳ hóa đơn, draft/bulk publish, import, reminder, webhook, đối soát nâng cao và báo cáo công nợ vẫn là backlog. Chu kỳ cấu hình theo hệ thống/loại phòng/hợp đồng cần quyết định sản phẩm trước khi triển khai.
- Face ID/người ở cùng còn khoảng trống: tenant chưa có route tự xem lịch sử ra/vào; người ở cùng chưa có account/invitation/consent riêng; camera chưa có stop/toggle hoặc mirror preview và chỉ có mock browser, chưa có hardware E2E.

### Boundary implementation kế tiếp được đề xuất — chưa phê duyệt

**POST-P6 — Tenant Access Status & History Read Model** là đề xuất duy nhất. Root cause: `QuyenRaVao` và `LichSuRaVao` đã có provenance, thời hạn và dữ liệu lịch sử, nhưng các route list/detail hiện chỉ cho Admin; tenant chỉ thấy trạng thái Face ID/quyền rút gọn và không có lịch sử của chính mình.

Boundary dự kiến chỉ thêm luồng đọc owner-scoped cho người thuê chính: route/view/template/navigation/test liên quan đến quyền hiện hành và lịch sử của chính tenant, filter/pagination, empty state và IDOR/permission gates. Không cho tenant xem ảnh sinh trắc học hoặc lịch sử người ở cùng; không thêm account/OTP/consent cho người ở cùng; không đổi FaceProfile mutation-on-GET; không thêm PIN/thẻ/QR; không sửa hardware recognition; không tự động hóa hóa đơn.

Không dự kiến model hoặc migration. Nếu implementation chứng minh cần schema mới, boundary phải dừng để xin duyệt lại. Browser matrix dự kiến gồm Tenant owner/tenant khác/Guest/Admin regression, populated/empty/filter/pagination tại `1440x900` và `390x844`, keyboard/focus/accessibility, IDOR/private-media/network/console gates; dữ liệu mutation chỉ được tạo trong `test_ndt_motel` và phải teardown. Chưa có source implementation nào được mở trong lượt reconciliation này.

## POST-P6 — Tenant Access Status & History Read Model

Trạng thái: **PASS (2026-10-12)**. Boundary đã được phê duyệt sau Backlog Reconciliation và triển khai thành một read model tenant duy nhất tại `/tai-khoan/quyen-va-lich-su-ra-vao/`.

### Contract đã triển khai

- Route GET-only ánh xạ tới `core.views_smart_room.quyen_va_lich_su_ra_vao_cua_toi`; Guest chuyển tới đăng nhập, Admin chuyển về dashboard Admin, tài khoản tenant không có `NguoiThue` nhận 404.
- Query bắt đầu từ `request.user -> NguoiThue` rồi khóa `QuyenRaVao.nguoi_thue` và `LichSuRaVao.nguoi_thue`. Không có detail endpoint nhận object ID; room options cũng chỉ lấy từ quyền/lịch sử của owner.
- Một màn hiển thị quyền hiện tại/cũ, đánh giá hiệu lực qua service residency hiện hành, lịch sử vào/ra và bộ lọc phòng/trạng thái/sự kiện/nguồn/ngày; lịch sử phân trang 20 dòng.
- Không hiển thị `ma_the`, ảnh/URL Face ID hoặc dữ liệu/lịch sử người ở cùng. Không POST, không mutation, không đổi Admin action, model, migration, FaceProfile, recognition/hardware hay billing.
- Navigation được thêm tại tenant Smart Room flyout, tenant navigation và account quick links. Template opt-in Foundation P5 cùng `tenant_access_history_post_p6.css`; CSS không nạp toàn site.

### Gate

BEFORE snapshot và artifact nằm tại `luu_tru/ban_sao_luu/tenant_access_status_history_post_p6_20261012_before/` và `luu_tru/kiem_thu/tenant_access_status_history_post_p6_20261012/`. Focused test đạt 13/13; regression Residency/P6H/shared navigation đạt 50/50; browser matrix đạt 1/1 với 16 capture ở 1440x900 và 390x844. Test DB `test_ndt_motel` đã teardown; live `ndt_motel` chỉ được handshake đọc.

## POST-P6 — Structured Access Decision Audit

Trạng thái: **PASS (2026-10-12)**. Đây là boundary local tối ưu sau Tenant Access Status & History: phần tenant visibility của `AUDIT-01` đã đóng, nhưng kết quả truy cập vẫn bị suy luận từ prefix tự do trong `LichSuRaVao.ghi_chu`.

- Migration `0028_lichsuravao_structured_result` thêm field lựa chọn có index `ket_qua`: `cho_phep`, `tu_choi`, `khong_xac_dinh`. Backfill chỉ phân loại bốn signature legacy đã biết; chuỗi mơ hồ giữ `khong_xac_dinh`, không đoán trạng thái.
- Face terminal, simulator và ghi nhận thủ công đều ghi `ket_qua` trực tiếp. `ghi_chu` tiếp tục giữ diễn giải tương thích lịch sử, không còn là nguồn quyết định cho dashboard hoặc UI.
- Dashboard metrics, Admin list/detail và Tenant read model đọc field cấu trúc. Admin và Tenant có filter kết quả; owner scoping, privacy, pagination và action Admin hiện hữu không đổi.
- Không thêm route, không đổi Face recognition/threshold, quyền cửa, dữ liệu sinh trắc học, companion identity, phần cứng hoặc dịch vụ ngoài.

Artifact tại `luu_tru/kiem_thu/structured_access_decision_audit_post_p6_20261012/`. Focused đạt 7/7; combined regression đạt 52/52; browser đạt 1/1 với 16 ảnh ở 1440x900 và 390x844; migration dry-run, compile, Django check và diff whitespace đều PASS. `AUDIT-01` hiện DONE.

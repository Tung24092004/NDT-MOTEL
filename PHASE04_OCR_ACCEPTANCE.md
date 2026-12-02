# PHASE 04 — OCR và đối chiếu chứng từ thanh toán

Ngày cập nhật: 28/11/2026

## Kết luận

Phase 04 đã hoàn thành phần sửa lỗi có thể nghiệm thu bằng unit test mà không
dùng CSDL. OCR chỉ tạo dữ liệu đề xuất; không còn đường xác nhận hóa đơn bằng
token chỉ dựa trên ảnh OCR. Admin phải dùng luồng đối soát thực nhận hiện có,
nhập số tiền và mã giao dịch đã kiểm tra từ tài khoản nhận.

Kết quả hiện tại: **33/33 unit test PASS**. Test tích hợp MariaDB chưa chạy vì
database test cách ly hiện dùng chung tên cố định và Phase 03 đang chạy song
song. Vì vậy tài liệu này không tuyên bố PASS tích hợp MariaDB.

## Nội dung đã thực hiện

- Parser phân biệt success, failure, processing, unknown, conflict; cụm “không
  thành công” không còn bị nhận nhầm là thành công.
- Số tiền ưu tiên trường có nhãn, loại phí/số dư/hạn mức, chấp nhận giá trị
  dưới 1.000 VND và giữ dấu âm để policy phía sau từ chối đúng.
- Nhiều số tiền có nhãn nhưng mâu thuẫn trả về không xác định (fail closed).
- Nội dung chuyển khoản và mã giao dịch có thể ghép từ nhiều dòng; mã lặp lại
  giống nhau không bị xem là mâu thuẫn.
- Hai lượt OCR mâu thuẫn về trạng thái hoặc dữ liệu không được hợp nhất thành
  kết quả thành công.
- Upload và runner đều giới hạn 5 MB; giới hạn 25 triệu pixel; chỉ nhận JPEG,
  PNG, WEBP; Tesseract có timeout mặc định 15 giây (1–60 giây).
- Không ghi log nội dung OCR, tên tệp hoặc dữ liệu ngân hàng.
- Việc gán executable toàn cục của pytesseract được bảo vệ khi chạy đồng thời.
- Render trang Admin không mở lại ảnh và không chạy lại Tesseract.
- Token xác nhận OCR cũ bị từ chối fail closed.
- Giữ các unique constraint hiện có cho SHA-256 ảnh, mã giao dịch OCR và claim
  giao dịch ngân hàng thực nhận.

## File thay đổi trong Phase 04

- core/dich_vu/ocr_chung_tu_thanh_toan.py
- core/dich_vu/doi_soat_hoa_don_ocr.py
- core/dich_vu/chung_tu_thanh_toan.py (chỉ phần validation ảnh; giữ nguyên
  các thay đổi có sẵn ngoài phạm vi)
- core/tests/test_phase04_ocr_regression.py
- core/tests/test_admin_ocr_review.py
- core/tests/test_invoice_reference_fix.py
- core/tests/test_payment_demo_auto_policy.py
- PHASE04_OCR_ACCEPTANCE.md

Không sửa core/models.py, migration, service tài chính dùng chung, file PayOS,
credential hoặc cấu hình database.

## Bằng chứng kiểm thử

Lệnh unit test không kết nối CSDL:

    & "D:\Initialize_NDT_TEST.ps1"
    $env:DJANGO_SETTINGS_MODULE = "motel_management.settings_test"
    & "D:\NDT_MOTEL\.venv\Scripts\python.exe" -B -c "import django, unittest; django.setup(); names=['core.tests.test_phase04_ocr_regression','core.tests.test_admin_ocr_review','core.tests.test_invoice_reference_fix','core.tests.test_payment_demo_auto_policy']; result=unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.loadTestsFromNames(names)); raise SystemExit(not result.wasSuccessful())"

Kết quả thực tế: Ran 33 tests ... OK.

Bao phủ: trạng thái, phủ định/mâu thuẫn, phí/số dư, số âm, số nhỏ, số tiền
mâu thuẫn, nội dung và mã nhiều dòng, kết quả lặp, hợp nhất hai lượt OCR,
timeout, byte/pixel/format, không OCR khi render, vô hiệu xác nhận OCR độc lập,
và hợp đồng unique chống trùng.

## Tiêu chí nghiệm thu tích hợp còn chờ

Chỉ chạy sau khi Phase 03 trả database test cố định test_ndt_motel:

1. Upload/OCR/GET/token không tạo LichSuThanhToan, không giảm công nợ và
   không xác nhận cọc.
2. Admin đối soát thực nhận hợp lệ tạo đúng một claim và đúng một khoản thu.
3. Hai request đồng thời cùng hash hoặc cùng mã giao dịch: tối đa một request
   thành công; request còn lại fail closed.
4. Retry chứng từ bị từ chối tạo attempt mới, không ghi đè attempt cũ.
5. Quyền chủ sở hữu và quyền xem ảnh riêng tư không thay đổi.
6. Timeout/ảnh lỗi/ảnh quá lớn không giữ khóa kéo dài và không làm thay đổi
   trạng thái tài chính.

## Hạn chế và mức ảnh hưởng

- **P1 — chưa nghiệm thu tích hợp:** OCR ở luồng upload chính vẫn nằm trong
  transaction do view dùng chung đang giữ khóa trước khi gọi service. Đưa OCR
  hoàn toàn ra ngoài khóa cần phối hợp sửa view dùng chung với Phase 03; không
  được tự ý thực hiện trong lượt song song này.
- **P1 — chưa có bằng chứng concurrency MariaDB:** unique constraint đã tồn
  tại và được kiểm tra cấu trúc, nhưng race thực tế cần test MariaDB.
- **P2 — độ chính xác:** chưa có bộ ảnh ngân hàng gán nhãn đủ lớn để công bố
  precision/recall. Parser chủ động fail closed nên ưu tiên an toàn hơn tỷ lệ
  tự đọc thành công.
- **P2 — ngôn ngữ:** máy hiện có Tesseract eng/osd, chưa có language pack
  tiếng Việt; ảnh không dấu hoặc OCR tiếng Anh ổn định hơn ảnh chữ Việt nhỏ.
- **P2 — hiệu năng:** khóa quanh pytesseract tránh race executable nhưng tuần
  tự hóa OCR trong một process. Cần benchmark trước khi tăng lưu lượng.

Các hạn chế trên không cho phép mô tả đồ án là “OCR tự xác nhận thanh toán”.
Có thể mô tả là “OCR hỗ trợ trích xuất và sàng lọc chứng từ, sau đó đối soát
độc lập với giao dịch thực nhận”.

## Nội dung cập nhật báo cáo đồ án

### Chương 1 — Bài toán và phạm vi

- Nêu rủi ro ảnh giả, ảnh giao dịch thất bại/đang xử lý và OCR sai.
- Xác định OCR là công cụ hỗ trợ đối soát, không phải nguồn sự thật tài chính.
- Mục tiêu: giảm thao tác nhập liệu nhưng vẫn yêu cầu webhook hợp lệ hoặc Admin
  kiểm tra tài khoản nhận trước khi ghi nhận tiền.

### Chương 2 — Cơ sở và thiết kế

- Trình bày pipeline Pillow → giới hạn tài nguyên → pytesseract → parser
  fail-closed → dữ liệu đề xuất → đối soát thực nhận.
- Mô tả máy trạng thái 5 giá trị, quy tắc phát hiện mâu thuẫn, chuẩn hóa nội
  dung và mã giao dịch.
- Trình bày bảo mật: private storage, kiểm tra quyền, hash SHA-256, unique mã
  giao dịch, giới hạn byte/pixel/format/timeout và không log dữ liệu nhạy cảm.
- Phân biệt rõ trường OCR với claim giao dịch ngân hàng đã xác minh.

### Chương 3 — Cài đặt và đánh giá

- Liệt kê 33 unit test và các nhóm lỗi hồi quy đã bao phủ.
- Báo cáo trung thực rằng test tích hợp/concurrency MariaDB đang chờ môi trường
  riêng; không gộp kết quả unit thành kết quả nghiệm thu toàn hệ thống.
- Nêu giới hạn language pack, thiếu corpus ảnh gán nhãn và benchmark.
- Đề xuất chỉ số tiếp theo: tỷ lệ đọc đủ 4 trường, false-success bằng 0 trên
  tập thất bại/đang xử lý, precision số tiền/mã, p95 thời gian OCR và tỷ lệ
  chuyển sang đối soát thủ công.

## Backup và rollback

Backup trước sửa:
D:\NDT_MOTEL_BACKUPS\PHASE04_OCR_20261128_215903

Manifest SHA-256:
D:\NDT_MOTEL_BACKUPS\PHASE04_OCR_20261128_215903\MANIFEST_SHA256.txt

Rollback phải copy từng file từ backup về đúng đường dẫn sau khi kiểm tra
workspace không có thay đổi mới của Phase 03. File regression mới không tồn tại
trong baseline; chỉ xóa khi có phê duyệt riêng, không dùng git clean,
git restore hoặc git reset.

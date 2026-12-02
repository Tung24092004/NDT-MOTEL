# PHASE 05 — FACE ID VÀ QUYỀN RA VÀO — ACCEPTANCE

Ngày cập nhật: 28/11/2026  
Trạng thái: IMPLEMENTED — INTEGRATION AND SECURITY VALIDATION PENDING

## 1. Kết luận

Đã triển khai các biện pháp hardening có thể thực hiện an toàn mà không sửa
model/migration và không dùng CSDL kiểm thử chung. YuNet, SFace và cosine
threshold 0,363 được giữ nguyên.

Kết quả unit/static hiện tại: **19/19 PASS**. Django system check: **PASS,
0 issues**. Đây không phải kết quả nghiệm thu tích hợp MariaDB, biometric
accuracy hoặc anti-spoof.

## 2. Nội dung đã triển khai

### Giới hạn dữ liệu ảnh

- Base64 tối đa tương ứng 5 MB decoded.
- Decode base64 strict.
- Chỉ nhận data URL image/jpeg hoặc image/png.
- Kiểm tra magic JPEG/PNG trước cv2.imdecode.
- Từ chối ảnh rỗng, sai channel, dimensions không hợp lệ và trên 12 triệu
  pixel.

### Quality gate dùng chung

- Tối thiểu 480x360.
- Brightness từ 45 đến 225.
- Laplacian sharpness tối thiểu 35.
- Đúng một khuôn mặt.
- YuNet result/landmarks phải hữu hạn và đủ cấu trúc.
- Face ratio từ 6% đến 65% frame.
- Enrollment và terminal cùng dùng quality gate server-side.
- Lỗi quality tại terminal được ghi thành quyết định từ chối có cấu trúc.

### Cache model và thread safety

- YuNet/SFace được cache theo worker thread.
- Không chia sẻ FaceDetectorYN giữa các thread vì setInputSize thay đổi state.
- Mỗi thread tái sử dụng một detector/recognizer, tránh tải model mỗi request.

### Transaction và race

- Enrollment xác thực quyền read-only trước khi inference.
- Decode, quality, detect, alignCrop, feature và JPEG encode chạy trước write
  transaction.
- Trong transaction, hồ sơ/hợp đồng/consent được đọc lại và khóa trước khi ghi.
- Quyết định terminal cuối khóa theo thứ tự phòng → hợp đồng → quyền, recheck
  eligible permission và ghi đúng một access log trong cùng transaction.

### Bảo mật dữ liệu và thông báo

- Django Admin không còn hiển thị raw face image hoặc face_encoding.
- Client không nhận nội dung exception nội bộ.
- Application logger không ghi ảnh, base64 hoặc embedding.
- Route ảnh permission-checked hiện có được giữ nguyên.
- UI ghi rõ cosine similarity không phải xác suất.
- Terminal hiển thị cảnh báo chưa có liveness/anti-spoof đã kiểm chứng và yêu
  cầu Admin giám sát trực tiếp.

## 3. File thay đổi

- core/views_smart_room.py
- core/admin.py (chỉ FaceProfileAdmin)
- static/js/smart_room_p6h.js
- templates/core/xac_thuc_face_id.html
- core/tests/test_phase05_face_security.py
- core/tests/test_face_terminal_decision.py
- core/tests/test_tenant_face_enrollment.py
- core/tests/test_cotenant_face_id_r07_02b.py
- PHASE05_FACE_ID_ACCEPTANCE.md

Không sửa core/models.py, migration, PayOS, OCR, service tài chính hoặc
credential.

Lưu ý: nhiều file trên đã có thay đổi từ luồng khác trước Phase 05. Bản vá chỉ
chạm các vùng Face ID được nêu; backup lưu đúng trạng thái ngay trước bản vá.

## 4. Kết quả kiểm thử thực tế

### Unit/static không CSDL

Đã chạy:

    core.tests.test_phase05_face_security
    core.tests.test_face05_camera_controls_post_p6

Kết quả:

    Ran 19 tests
    OK

Bao phủ:

- JPEG/PNG hợp lệ;
- base64 sai, quá lớn, MIME/format sai;
- pixel limit;
- resolution, tối, sáng, blur;
- nhiều khuôn mặt, face ratio và landmarks;
- cache cùng thread và tách detector giữa hai thread;
- inference trước write transaction;
- recheck quyền với select_for_update;
- Django Admin không lộ raw biometric;
- nhãn cosine và cảnh báo anti-spoof.

### Kiểm tra khác

- Python syntax: 6 file PASS.
- Django manage.py check: PASS, 0 issues.
- Không tạo hoặc kết nối test database trong các lệnh trên.

### Chưa chạy

- Test enrollment/terminal có fixture CSDL.
- MariaDB integration/concurrency.
- Race thực tế giữa revoke/expire và verify.
- Bộ ảnh/video thật đã ẩn danh.
- FAR, FRR, ROC/DET và presentation attack.

Không báo PASS cho các hạng mục này.

## 5. Blocker còn lại

### P0 — Liveness/anti-spoof

Chưa có giải pháp đáng tin cậy trong dependencies và model hiện tại. Một frame
YuNet + SFace không phân biệt chắc chắn người thật với ảnh in, màn hình hoặc
video replay.

Không triển khai blink/head-turn hình thức vì dễ replay và có thể tạo cảm giác
an toàn giả. Điều kiện để triển khai thực tế:

1. Bộ webcam đích và threat model cụ thể.
2. Dataset PAD có consent, gồm print/display/video và điều kiện ánh sáng thật.
3. Active challenge nhiều frame có nonce/thời hạn, kết hợp passive PAD đã đánh
   giá độc lập.
4. Báo APCER/BPCER hoặc attack success rate; fail closed khi không rõ.
5. Admin giám sát trực tiếp cho đến khi các tiêu chí trên đạt.

### P1 — Private biometric storage cần model/migration

FaceProfile.anh_dai_dien vẫn dùng default MEDIA_ROOT và embedding vẫn là JSON
text trong CSDL. Chuyển sang private/encrypted storage một cách tái lập cần:

- sửa storage của ImageField;
- migration/state migration;
- chuyển file hiện hữu;
- cấu hình web server không serve face_profiles;
- encryption/rotation và retention/purge;
- xử lý backup cũ chứa biometric data.

Theo quy tắc nhiệm vụ, chưa tự ý sửa model/migration. App-level route và Django
Admin đã được harden nhưng không thay thế private storage ở tầng deployment.

### P1 — Quyết định thiết bị vật lý

Server đã khóa và ghi quyết định atomic, nhưng chưa có giao thức thiết bị cửa
với signed short-lived token, nonce và permission revision. Nếu tích hợp khóa
vật lý, cần thiết kế này để ngăn replay và thu hồi ngay sau response.

### P2 — Threshold và accuracy

Giữ 0,363 theo yêu cầu. Chưa có dữ liệu đủ để hiệu chỉnh hoặc tuyên bố accuracy.

## 6. Tiêu chí nghiệm thu tích hợp tiếp theo

1. MariaDB: revoke/expire/verify đồng thời chỉ tạo quyết định phù hợp trạng thái
   đã khóa; đúng một log cho mỗi request.
2. Enrollment concurrent không gắn cùng khuôn mặt cho hai profile.
3. Rollback DB không để file sinh trắc học mồ côi.
4. Owner/Admin xem ảnh được; user khác và direct MEDIA_URL bị 404/deny ở cả
   Django và reverse proxy.
5. Request quá byte/pixel/format và camera quality xấu không chạy inference.
6. Benchmark xác nhận model chỉ tải một lần mỗi worker thread và không có race
   setInputSize.
7. Corpus ẩn danh: đo FAR/FRR theo camera/ánh sáng/pose.
8. PAD corpus: ảnh in, màn hình, video replay không được cấp quyền trước khi bỏ
   chế độ Admin giám sát.

## 7. Backup và rollback

Backup:

    D:\NDT_MOTEL_BACKUPS\PHASE05_FACE_ID_20261128_221209

Manifest:

    D:\NDT_MOTEL_BACKUPS\PHASE05_FACE_ID_20261128_221209\MANIFEST_SHA256.txt

Rollback phải copy từng file sau khi xác nhận không ghi đè thay đổi mới của
Copilot. Không dùng git reset, git clean hoặc git restore.

## 8. Nội dung cần cập nhật báo cáo đồ án

### Chương 1

- Hệ thống hiện là face matching có Admin giám sát, chưa phải anti-spoof.
- Nêu threat model ảnh in/display/video, payload ảnh độc hại, rò rỉ template và
  race thu hồi quyền.

### Chương 2

- Pipeline: strict decode → byte/pixel/format → quality → YuNet/landmarks →
  SFace 128 chiều → cosine 0,363 → atomic entitlement decision.
- Giải thích cache model theo thread vì FaceDetectorYN mutable.
- Phân biệt similarity, confidence, probability và liveness.
- Mô tả room/contract/stay/consent/permission binding và final lock order.

### Chương 3

- Ghi 19 unit/static test PASS, system check PASS.
- Không gộp kết quả này thành biometric accuracy hoặc MariaDB concurrency PASS.
- Liệt kê threshold 0,363 là baseline chưa hiệu chỉnh.
- Ghi private storage/migration, PAD và physical-device token là công việc còn
  lại.
- Khi có corpus, bổ sung FAR, FRR, ROC/DET, APCER/BPCER, p50/p95 latency và
  concurrency.

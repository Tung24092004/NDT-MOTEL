# PHASE 05 — FACE ID VÀ QUYỀN RA VÀO — SOURCE AUDIT

Ngày rà soát: 28/11/2026  
Trạng thái: AUDITED — REMEDIATION PENDING

## 1. Phạm vi và phương pháp

Rà soát chỉ đọc các thành phần Face ID, consent sinh trắc học, quyền ra vào,
camera và giao diện kết quả. Không ghi CSDL, không gọi PayOS, không khởi động
hoặc dừng website, không sửa source dùng chung và không chạy test dùng CSDL.

Probe độc lập chỉ tải model ONNX bằng OpenCV, chạy detector trên ảnh trắng tổng
hợp và kiểm tra phép cosine trên vector tổng hợp. Không dùng ảnh cư dân.

Các file chính đã đọc:

- core/views_smart_room.py
- core/dich_vu/quyen_ra_vao.py
- core/dich_vu/luu_tru.py
- core/dich_vu/dong_y_sinh_trac_hoc.py
- core/models.py
- static/js/smart_room_p6h.js
- templates/core/xac_thuc_face_id.html
- các test Face ID/quyền ra vào liên quan

## 2. Baseline kỹ thuật

### 2.1 Thư viện và model

- opencv-python 4.10.0.84, cv2.__version__ = 4.10.0.
- NumPy 2.5.3.
- Pillow 13.0.0.
- OpenCV build có dnn, objdetect, imgproc, imgcodecs và videoio.
- YuNet: models/face_detection_yunet_2023mar.onnx, 232.589 byte.
- SHA-256 YuNet:
  8F2383E4DD3CFBB4553EA8718107FC0423210DC964F9F4280604804ED2552FA4.
- SFace: models/face_recognition_sface_2021dec.onnx, 38.696.353 byte.
- SHA-256 SFace:
  0BA9FBFA01B5270C96627C4EF784DA859931E02F04419C829E83484087C34E79.

Source tạo YuNet với input 320x320, score threshold 0,4, NMS threshold 0,3 và
top-k 5000 tại core/views_smart_room.py:1416-1441.

### 2.2 Probe an toàn

Kết quả trên máy audit:

| Probe | Kết quả |
|---|---:|
| Tải YuNet | 0,0247 giây |
| Tải SFace | 0,1283 giây |
| Detect ảnh trắng 480x360 | 0,0356 giây, 0 khuôn mặt |
| Cosine vector giống nhau | 1,0000 |
| Cosine vector đối nghịch | -1,0000 |

Hai model tải và khởi tạo thành công. Probe không phải benchmark production và
không chứng minh độ chính xác trên khuôn mặt thực.

## 3. Đánh giá pipeline hiện tại

### 3.1 Phát hiện, landmarks, căn chỉnh và embedding

- YuNet trả bbox, landmarks và confidence; source kiểm tra không có hoặc nhiều
  hơn một khuôn mặt tại core/views_smart_room.py:1470-1494.
- SFace alignCrop sử dụng bbox/landmarks YuNet trước khi tạo embedding 128
  phần tử float32 tại dòng 1496-1506. Đây là cách ghép YuNet/SFace phù hợp.
- Embedding được kiểm tra đúng shape (1,128), dtype float32, hữu hạn và khác
  vector 0 tại dòng 1509-1517.
- Embedding lưu dưới dạng JSON text và được parse fail-closed khi sai shape,
  NaN, infinity hoặc rỗng.
- Không có kiểm tra riêng độ tin cậy landmark, góc yaw/pitch/roll, che mặt,
  độ nét, độ tương phản hoặc bbox vượt biên trước alignCrop.

### 3.2 Ngưỡng similarity

Ngưỡng cosine thực tế là 0,363 ở cả:

- chống đăng ký cùng khuôn mặt cho hai hồ sơ: dòng 2532;
- xác thực ra/vào: dòng 3137.

Điểm bằng 0,363 được cho phép; test hiện có kiểm tra biên 0,362999/0,363.
Ngưỡng này chưa được hiệu chỉnh bằng dữ liệu camera, ánh sáng và dân số sử
dụng thực tế của NDT MOTEL. Dùng cùng một ngưỡng cho duplicate enrollment và
authentication cũng chưa có bằng chứng thực nghiệm.

### 3.3 Chất lượng ảnh

Đăng ký hiện có:

- tối thiểu 480x360;
- brightness trung bình từ 45 đến 225;
- đúng một khuôn mặt;
- tỷ lệ diện tích khuôn mặt tối thiểu 6%.

Xác thực tại terminal chỉ kiểm tra decode, số khuôn mặt và embedding hợp lệ.
Không áp dụng lại độ phân giải, brightness hoặc face ratio; cũng không kiểm tra
blur, backlight cục bộ, pose, occlusion và khuôn mặt quá gần.

Brightness đang lấy trung bình toàn frame, vì vậy nền sáng có thể che khuôn mặt
tối và nền tối có thể làm hỏng một khuôn mặt đủ sáng.

### 3.4 Luồng cơ sở, phòng và chiều ra/vào

- Terminal chỉ cho Admin vận hành.
- UI hiển thị cơ sở kèm từng phòng trong một select; backend nhận room ID và
  lấy cơ sở từ quan hệ phòng, nên không có cặp cơ sở/phòng rời để giả mạo.
- Chiều chỉ nhận vao hoặc ra; giá trị khác bị từ chối.
- Backend lọc quyền theo đúng phòng đã chọn và kiểm tra lại quyền trước khi cho
  phép.
- UI có trạng thái camera, timeout client 30 giây, stop track, thông báo lỗi
  permission/camera và vùng aria-live cho kết quả.

### 3.5 Người thuê, người ở cùng và thời hạn

Các kiểm soát tốt đã xác nhận:

- FaceProfile chỉ gắn đúng một chủ thể bằng model constraint.
- Quyền chỉ cấp cho một chủ thể, đúng phòng và hợp đồng.
- grant_access khóa room → contract → subject → right, kiểm tra hợp đồng, cư
  trú, ngày vào/ra và thời hạn; active_access_key chống quyền hoạt động trùng.
- Người ở cùng phải được Admin xác minh, đang ở đúng đợt cư trú và có consent
  sinh trắc học còn hiệu lực.
- Enrollment người ở cùng không tự tạo quyền phòng.
- Terminal chỉ lấy eligible permissions của đúng phòng và chỉ so với hồ sơ đã
  xác thực/có consent.
- Quyền tạm khóa, thu hồi, hết hạn, sai phòng hoặc hết hợp đồng đều bị từ chối.

### 3.6 Giao diện kết quả

Giao diện phân biệt rõ đang xử lý, được phép, từ chối và lỗi. Khi thành công,
UI hiển thị người, phòng, cơ sở, loại quyền, chiều, similarity và hạn quyền.
DOM được dựng bằng textContent nên dữ liệu phản hồi không được chèn như HTML.

Một số lỗi backend không được ghi LichSuRaVao, gồm nhiều khuôn mặt, embedding
camera không hợp lệ và exception hệ thống. Điều này làm audit trail không đầy
đủ dù UI vẫn báo lỗi.

## 4. Phát hiện theo mức độ nghiêm trọng

### P0 — Critical

#### P0-01: Không có liveness/anti-spoof

Source chỉ gửi một frame JPEG và quyết định bằng cosine similarity. Không có
challenge ngẫu nhiên, theo dõi nhiều frame, blink/head movement, depth, texture
anti-spoof hoặc model presentation-attack detection.

Ảnh in, ảnh trên điện thoại hoặc video của người đã đăng ký có khả năng được
YuNet/SFace coi là khuôn mặt thật. Terminal yêu cầu tài khoản Admin làm giảm
khả năng khai thác từ Internet nhưng không ngăn presentation attack tại camera.
Vì kết quả có thể cấp quyền vật lý, đây là P0.

Phương án:

1. Trước mắt ghi rõ hệ thống là “face matching có giám sát”, không tuyên bố
   chống giả mạo; yêu cầu Admin quan sát trực tiếp.
2. Thêm active liveness nhiều frame với challenge ngẫu nhiên và timeout.
3. Bổ sung passive anti-spoof đã đánh giá trên camera đích.
4. Fail closed khi liveness không rõ; lưu kết quả liveness có cấu trúc.
5. Không hạ threshold để bù cho liveness kém.

### P1 — High

#### P1-01: Dữ liệu sinh trắc học chưa có private storage và retention hoàn chỉnh

Ảnh FaceProfile dùng ImageField upload_to face_profiles dưới MEDIA_ROOT; không
dùng storage riêng như chứng từ thanh toán. Route Django chặn URL legacy và
view ảnh có kiểm tra quyền, nhưng production vẫn phải bảo đảm web server không
serve trực tiếp MEDIA_ROOT/face_profiles.

Embedding lưu JSON rõ trong CSDL. Workspace còn một SQL backup không được Git
theo dõi có chứa dữ liệu FaceProfile thô; media/face_profiles có file cục bộ,
dù không file nào được Git theo dõi. Vô hiệu hồ sơ, rút consent hoặc kết thúc
hợp đồng vẫn cố ý giữ ảnh/embedding không thời hạn.

Phương án: private storage bắt buộc, encryption at rest, quyền file tối thiểu,
backup mã hóa, chính sách retention/xóa hoặc vô danh hóa, quy trình rút consent,
và không hiển thị embedding trong Django Admin.

#### P1-02: Xác thực thiếu quality gate

Terminal không có giới hạn độ phân giải, brightness, face ratio, blur, pose,
occlusion hoặc confidence landmark như enrollment. Chênh lệch này làm tăng
false reject và có thể tăng false accept trên ảnh kém.

Phương án: dùng chung một quality service cho enrollment và verification,
đánh giá vùng mặt thay vì toàn frame, đặt min/max bbox, blur, pose, occlusion
và confidence; trả mã lỗi có cấu trúc.

#### P1-03: Decode ảnh base64 không có giới hạn cục bộ

_face_image_from_base64 gọi base64.b64decode rồi cv2.imdecode mà không kiểm tra
chiều dài encoded/decoded, magic format, kích thước pixel hoặc validate=True.
Giới hạn request mặc định nếu có không thay thế giới hạn ngay tại service.

Phương án: giới hạn byte trước/sau decode, chỉ JPEG/PNG, giới hạn pixel và
dimensions, decode base64 strict, timeout/budget inference và rate limit.

#### P1-04: Enrollment giữ transaction/row lock trong toàn bộ inference

face_id_dang_ky mở transaction và select_for_update trước decode, quality,
load model, scan duplicate, encode ảnh, ghi file, đồng bộ quyền và notification.
Điều này giữ khóa lâu. File storage không rollback cùng CSDL, có thể sinh file
mồ côi hoặc giữ nhiều ảnh cũ khi request thất bại/cập nhật.

Phương án: xử lý ảnh/model ngoài lock, sau đó transaction ngắn để kiểm tra lại
revision/eligibility và ghi dữ liệu; dùng file tạm + on_commit; dọn file có
phạm vi rõ ràng khi rollback.

#### P1-05: Race giữa kiểm tra quyền và quyết định mở cửa

Verification đọc candidate permissions không khóa. Source có recheck trước khi
ghi log cho phép, nhưng quyền vẫn có thể bị thu hồi ngay sau recheck và trước
khi thiết bị vật lý thực thi. Hiện response web chính là quyết định.

Phương án: tạo access-decision service atomic có revision/idempotency, khóa
quyền ở bước commit quyết định, và để thiết bị chấp nhận token ký ngắn hạn gắn
room, direction, permission revision và nonce.

#### P1-06: Upload ảnh thủ công không có validation chuyên biệt

Nhánh Admin cập nhật ảnh gán request.FILES trực tiếp vào ImageField, không có
giới hạn byte/pixel/format như camera. Ảnh này không tự tạo embedding, nhưng
vẫn là dữ liệu nhạy cảm và có thể gây storage/decode risk về sau.

Phương án: validator dùng chung, private storage và immutable audit cho thay
đổi ảnh.

### P2 — Medium

#### P2-01: Threshold 0,363 chưa được hiệu chỉnh tại NDT MOTEL

Cần corpus ẩn danh theo camera thật, ánh sáng, kính/khẩu trang, pose và nhóm
người khác nhau; báo FAR, FRR, ROC/DET và chọn threshold theo mục tiêu an toàn.
Duplicate enrollment nên có ngưỡng/quy trình review riêng.

#### P2-02: Model được tải lại trên mỗi request

Probe đo khoảng 0,153 giây chỉ để khởi tạo YuNet + SFace. Source không cache
model và sau đó còn detect/inference. Điều này tăng latency, CPU/RAM và giữ
transaction enrollment lâu hơn.

Phương án: model singleton/thread-safe hoặc worker inference riêng; warm-up,
health check và benchmark concurrency. Không dùng một detector mutable đồng
thời nếu chưa có lock/pool vì setInputSize thay đổi state.

#### P2-03: So khớp tuyến tính và duplicate scan toàn hệ thống

Mỗi verification parse JSON và so tuần tự mọi profile đủ quyền trong phòng.
Enrollment quét mọi profile đã xác thực toàn hệ thống. Độ phức tạp O(N), không
có index vector hoặc cache đã version hóa.

Phương án: cache embedding hợp lệ theo profile revision, giới hạn candidate
theo quyền trước (đã làm ở verification), và benchmark trước khi cân nhắc ANN.

#### P2-04: Audit log chưa bao phủ mọi quyết định

Nhiều khuôn mặt và feature camera lỗi trả response nhưng không tạo log. Exception
cũng không có event cấu trúc. Ngược lại một số ảnh lỗi có log. Hành vi không
nhất quán gây khó điều tra.

Phương án: một decision recorder duy nhất cho granted/denied/error, reason code
cấu trúc, latency/model version/liveness result; không lưu ảnh frame mặc định.

#### P2-05: Lộ chi tiết exception

Hai endpoint trả “Lỗi xử lý Face ID: str(exception)” cho client. Nội dung có
thể lộ đường dẫn model, lỗi storage hoặc nội bộ hệ thống.

Phương án: client nhận mã lỗi chung/correlation ID; chi tiết vào log bảo vệ và
không chứa embedding/ảnh.

#### P2-06: Chưa xác minh checksum/provenance model lúc runtime

Model tồn tại và tải được, dependencies đã pin, nhưng source chỉ kiểm tra file
tồn tại. Không có manifest/version/checksum gate khi startup.

Phương án: manifest model gồm tên, nguồn, license, SHA-256, input/output và
threshold đã hiệu chỉnh; startup fail closed khi hash sai.

#### P2-07: Consent và retention không đối xứng giữa hai loại chủ thể

Người ở cùng có event consent append-only và kiểm tra latest event. Người thuê
chính chủ yếu dùng boolean/timestamp trên FaceProfile. Source chưa có workflow
rút consent tương đương và không xóa/khóa cryptographic access tới template.

Phương án: consent event thống nhất cho mọi chủ thể, purpose/version rõ ràng,
withdrawal có hiệu lực tức thời và retention job có audit.

### P3 — Low

#### P3-01: UI hiển thị similarity thô

Chỉ Admin thấy điểm, nhưng số này dễ bị hiểu nhầm là phần trăm tin cậy và có
thể hỗ trợ thử lặp. Nên ghi “cosine similarity”, làm tròn hợp lý, không trình
bày như xác suất và cân nhắc ẩn trên terminal thường.

#### P3-02: Thông báo camera tốt nhưng chưa hướng dẫn quality đầy đủ

UI xử lý secure context, permission denied, runtime stop và client timeout tốt.
Nên bổ sung hướng dẫn pose/ánh sáng/khoảng cách theo reason code backend và
thông báo rõ hệ thống chưa có anti-spoof.

## 5. Kế hoạch xử lý đề xuất

### Giai đoạn A — Chặn rủi ro vật lý và dữ liệu

1. Xác định terminal hiện tại chỉ vận hành có giám sát cho đến khi có liveness.
2. Private/encrypted storage và đóng đường serve trực tiếp face_profiles.
3. Giới hạn byte/pixel/format và quality gate dùng chung.
4. Không trả exception nội bộ; bổ sung rate limit.
5. Thiết kế retention/rút consent và xử lý backup chứa biometric data.

### Giai đoạn B — Quyết định truy cập tin cậy

1. Liveness nhiều frame và anti-spoof.
2. Access-decision service atomic, token thiết bị ngắn hạn, nonce/revision.
3. Audit event cấu trúc cho mọi kết quả.
4. Tách inference khỏi transaction enrollment và quản lý file theo commit.

### Giai đoạn C — Độ chính xác và hiệu năng

1. Bộ ảnh/video đã ẩn danh và có consent cho evaluation.
2. Hiệu chỉnh threshold, báo FAR/FRR/ROC/DET.
3. Model cache/pool thread-safe, benchmark p50/p95 và concurrency.
4. Manifest/checksum/license cho ONNX.

## 6. Tiêu chí nghiệm thu Phase 05

### An toàn xác thực

- Ảnh in, ảnh màn hình và video replay trong bộ PAD không được cấp quyền.
- Challenge hết hạn/sai thứ tự/thiếu frame phải fail closed.
- Không có quyền đúng phòng/hợp đồng/thời hạn/consent thì luôn denied.
- Thu hồi quyền đồng thời với verification không thể tạo quyết định granted có
  hiệu lực sau revision thu hồi.

### Chất lượng và độ chính xác

- Công bố corpus, cách ẩn danh, consent và phân chia train/calibration/test.
- Có FAR, FRR, ROC/DET theo camera và điều kiện ánh sáng thực.
- Threshold auth và duplicate enrollment có căn cứ riêng.
- Nhiều mặt, không mặt, blur, tối/sáng, quá gần/xa, pose/occlusion đều có
  reason code và không ghi nhầm danh tính.

### Bảo mật và riêng tư

- Ảnh/embedding không truy cập trực tiếp qua MEDIA_URL.
- Storage và backup mã hóa; log không chứa ảnh/embedding.
- Byte/pixel/format/rate/timeout được giới hạn server-side.
- Consent, withdrawal, retention và purge có test/audit cho cả tenant và
  co-tenant.
- Model hash sai làm health check fail closed.

### Hiệu năng và vận hành

- Model không tải lại theo request.
- Không giữ row lock trong decode/inference.
- Có p50/p95 và test concurrency theo tải dự kiến.
- Mọi granted/denied/error tạo đúng một audit event idempotent.

## 7. Ảnh hưởng đến báo cáo đồ án

### Chương 1

- Mô tả đúng mục tiêu hiện tại là face detection + face matching + kiểm tra
  entitlement; chưa phải hệ thống nhận diện chống giả mạo hoàn chỉnh.
- Nêu threat model: ảnh in, màn hình/video replay, chiếm session terminal,
  rò rỉ template và race thu hồi quyền.

### Chương 2

- Trình bày YuNet bbox/5 landmarks, alignCrop SFace, embedding 128 chiều và
  cosine threshold.
- Tách rõ identity matching, liveness và authorization là ba lớp độc lập.
- Mô tả binding subject → stay → contract → room → permission → time window.
- Bổ sung consent, retention, encryption, model provenance và audit design.

### Chương 3

- Ghi đúng OpenCV/model/hash và cấu hình detector hiện tại.
- Không gọi similarity 0,363 là “độ chính xác 99%” nếu chưa có corpus.
- Tách kết quả unit/integration với kết quả biometric evaluation.
- Báo latency model load hiện đo được chỉ là probe máy phát triển.
- Đưa FAR/FRR/PAD attack success rate, p95 latency và concurrency vào phần
  nghiệm thu sau khi có dữ liệu ẩn danh được phép sử dụng.

## 8. Kết luận

Phần authorization theo phòng/hợp đồng/cư trú/consent có nền tảng tốt và nhiều
nhánh fail-closed. Pipeline YuNet → landmarks → SFace hoạt động về mặt kỹ thuật.
Tuy nhiên hệ thống chưa đủ điều kiện gọi là kiểm soát ra vào Face ID an toàn
ngoài môi trường demo có giám sát vì thiếu liveness/anti-spoof và còn rủi ro
lưu trữ sinh trắc học, quality gate, transaction/inference và race quyết định.

Không có source nào được sửa trong audit này ngoài việc tạo tài liệu này.

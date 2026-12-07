# NDT MOTEL

NDT MOTEL là hệ thống quản lý nhà trọ/cho thuê phòng được xây dựng bằng Django. Project bao phủ gần như toàn bộ vòng đời lưu trú: công khai phòng, đặt và giữ phòng, xác nhận cọc, hợp đồng, hóa đơn hàng tháng, thanh toán, sửa chữa, người ở cùng, trả phòng, thông báo, kiểm soát ra vào và nhật ký kiểm toán.

Project hiện được tối ưu cho môi trường local/demo trên Windows với MariaDB chạy ở cổng `3307`. Cấu hình production đã có cơ chế fail-closed và tách vùng lưu trữ, nhưng không nên đưa website lên Internet trước khi hoàn tất các hạng mục hardening được nêu trong phần [Giới hạn hiện tại](#giới-hạn-hiện-tại).

> Tài liệu này được đối chiếu với mã nguồn tại ngày 07/12/2026. Cấu trúc hiện tại gồm 56 model nghiệp vụ, 72 migration của app `core`, 55 module service, 189 khai báo route, 154 template và 203 file test.

## Mục lục

- [Chức năng chính](#chức-năng-chính)
- [Luồng nghiệp vụ tổng quát](#luồng-nghiệp-vụ-tổng-quát)
- [Công nghệ sử dụng](#công-nghệ-sử-dụng)
- [Kiến trúc source](#kiến-trúc-source)
- [Cài đặt local](#cài-đặt-local)
- [Chạy bằng script có sẵn](#chạy-bằng-script-có-sẵn)
- [Cấu hình môi trường](#cấu-hình-môi-trường)
- [Kiểm thử và kiểm tra hệ thống](#kiểm-thử-và-kiểm-tra-hệ-thống)
- [Các lệnh quản trị](#các-lệnh-quản-trị)
- [Triển khai production](#triển-khai-production)
- [Bảo mật và tính toàn vẹn dữ liệu](#bảo-mật-và-tính-toàn-vẹn-dữ-liệu)
- [Giới hạn hiện tại](#giới-hạn-hiện-tại)
- [Tài liệu bổ sung](#tài-liệu-bổ-sung)

## Chức năng chính

### Khách chưa đăng nhập

- Xem trang chủ, danh sách và chi tiết phòng.
- Lọc phòng theo điều kiện hiển thị công khai và khả năng còn chỗ.
- Xem hướng dẫn thuê phòng, chính sách hỗ trợ và trung tâm trợ giúp.
- Đăng ký, đăng nhập tài khoản.

### Người thuê/người cư trú

- Tạo yêu cầu đặt phòng, khai báo số người ở và người đi cùng.
- Lưu snapshot giá, ưu đãi, tiền cọc và điều khoản tại thời điểm đặt.
- Theo dõi yêu cầu đặt phòng, thanh toán cọc và gửi yêu cầu hủy.
- Xem, phản hồi, chấp thuận và xuất PDF hợp đồng/phụ lục.
- Gửi yêu cầu gia hạn hoặc trả phòng; theo dõi quyết toán cọc và công nợ.
- Xem hóa đơn, lịch sử giao dịch và thực hiện thanh toán qua kênh được bật.
- Tải chứng từ thanh toán để OCR hỗ trợ trích xuất và đối soát.
- Tạo và theo dõi yêu cầu sửa chữa.
- Nhận thông báo theo đúng tài khoản/ngữ cảnh lưu trú.
- Quản lý người ở cùng, lời mời xác minh danh tính, yêu cầu ở chung và yêu cầu rời lưu trú.
- Tải hồ sơ CCCD vào vùng lưu trữ riêng khi hệ thống đã cấu hình khóa mã hóa.
- Xem Face ID, quyền ra vào và lịch sử ra vào thuộc phạm vi của mình.

### Quản trị viên

- Dashboard vận hành và các báo cáo doanh thu/công nợ.
- Quản lý cơ sở, phòng, thư viện ảnh, giá và chế độ tính điện/nước/dịch vụ.
- Duyệt đặt phòng, đối soát cọc, xử lý hủy và tạo hợp đồng.
- Quản lý vòng đời hợp đồng, phiên bản review, phụ lục, gia hạn và trả phòng.
- Tạo draft, phát hành và điều chỉnh hóa đơn; chốt chỉ số điện hàng loạt.
- Xử lý thanh toán, biên nhận, khoản dư, hoàn tiền và ngoại lệ đối soát.
- Theo dõi kênh payOS, sự kiện ngân hàng và claim giao dịch.
- Quản lý người thuê, người ở cùng, xác minh danh tính và chuyển giao người thuê chính.
- Xử lý sửa chữa, chính sách hỗ trợ và thông báo.
- Quản lý Face Profile, quyền ra vào và lịch sử ra vào Smart Room.
- Xem nhật ký thao tác và lịch sử chuyển trạng thái.

### Tích hợp chuyên biệt

**payOS**

- Tạo checkout cho cọc hoặc hóa đơn khi `PAYOS_ENABLED=true`.
- Nhận webhook, kiểm tra trạng thái provider, chuẩn hóa sự kiện ngân hàng và chống ghi nhận trùng.
- Có màn hình quản trị để rà soát sự kiện cần xử lý thủ công.
- Khi tắt payOS, các credential không được nạp vào settings.

**OCR chứng từ thanh toán**

- Dùng Pillow, OpenCV và Tesseract để đọc ảnh JPEG/PNG/WEBP.
- Có giới hạn kích thước, số pixel, timeout và parser fail-closed.
- OCR chỉ tạo dữ liệu gợi ý. Nguồn sự thật tài chính vẫn là webhook hợp lệ hoặc giao dịch thực nhận đã được Admin kiểm tra.

**Face ID/Smart Room**

- Dùng OpenCV YuNet để phát hiện/căn chỉnh khuôn mặt và SFace để tạo/so khớp embedding.
- Có quality gate về độ phân giải, độ sáng, độ nét, số khuôn mặt và tỷ lệ khuôn mặt.
- Quyền mở cửa phụ thuộc đồng thời vào danh tính, hợp đồng/lưu trú, phòng, khoảng hiệu lực và trạng thái quyền.
- Mọi quyết định cho phép/từ chối được thiết kế để ghi lịch sử có cấu trúc.

## Luồng nghiệp vụ tổng quát

```mermaid
flowchart LR
    A[Phòng công khai] --> B[Yêu cầu đặt phòng]
    B --> C[Giữ phòng và cọc]
    C --> D[Admin đối soát]
    D --> E[Hợp đồng nháp]
    E --> F[Người thuê chấp thuận]
    F --> G[Kích hoạt lưu trú]
    G --> H[Hóa đơn hàng tháng]
    H --> I[Thanh toán và biên nhận]
    G --> J[Người ở cùng và quyền ra vào]
    G --> K[Sửa chữa / thông báo]
    G --> L[Gia hạn hoặc trả phòng]
    L --> M[Chốt công nợ và quyết toán cọc]
```

Các chuyển trạng thái quan trọng được xử lý trong service có transaction, khóa hàng và/hoặc khóa idempotency. Model còn có unique/check constraint để ngăn nhiều cọc đang hoạt động, nhiều yêu cầu đang chờ, nhiều biên nhận hoặc claim trùng cùng giao dịch.

## Công nghệ sử dụng

| Nhóm | Thành phần |
|---|---|
| Backend | Python, Django 5.2.19 |
| Cơ sở dữ liệu | MariaDB/MySQL qua PyMySQL |
| Giao diện | Django Templates, HTML, CSS, JavaScript thuần |
| Ảnh/OCR | Pillow, OpenCV, pytesseract |
| Face ID | YuNet + SFace (`.onnx`) |
| Thanh toán | payOS SDK, VietQR/QR code |
| PDF | ReportLab |
| Mã hóa | `cryptography` |
| Kiểm thử trình duyệt | Playwright |
| Môi trường hiện có | CPython 3.14.4 trong `.venv` cục bộ |

Toàn bộ phiên bản package được ghim trong `requirements.txt`. File `db.sqlite3` ở thư mục gốc không phải database runtime mặc định; settings chính sử dụng MariaDB.

## Kiến trúc source

```text
NDT_MOTEL/
├── core/
│   ├── models.py                 # Model miền nghiệp vụ chính
│   ├── payos_models.py           # Request và event payOS
│   ├── views_*.py                # View tách theo phân hệ
│   ├── dich_vu/                  # Service và quy tắc nghiệp vụ
│   ├── management/commands/      # Lệnh kiểm tra/đồng bộ/seed
│   ├── migrations/               # Lịch sử schema 0001 → 0072
│   ├── tests/                    # Unit, integration, browser, visual QA
│   ├── templatetags/             # Bộ lọc/tag cho template
│   └── private_storage.py        # Storage không có public URL
├── motel_management/
│   ├── settings.py               # Settings local mặc định
│   ├── settings_development.py   # Local + host tunnel được kiểm soát
│   ├── settings_production.py    # Production fail-closed
│   ├── settings_test.py          # Test MariaDB cách ly
│   ├── urls.py                   # Root URL configuration
│   └── trinh_chay_test*.py       # Test runner có guard database
├── templates/core/               # Server-rendered UI
├── static/                       # CSS, JS, ảnh tĩnh
├── models/                       # YuNet và SFace ONNX
├── private_uploads/              # Chứng từ/CCCD riêng tư, không commit
├── media/                        # Media runtime, không commit
├── docs/                         # Audit, bản đồ source, báo cáo UI/UX
├── tools/                        # Wrapper Django, backup, scheduler
├── manage.py
├── requirements.txt
└── .env.example                  # Mẫu biến production, không chứa secret
```

### Trách nhiệm từng lớp

- `models.py` giữ schema, trạng thái, quan hệ, snapshot và ràng buộc dữ liệu.
- `views_*.py` chịu trách nhiệm HTTP, phân quyền, parse form và render/redirect.
- `core/dich_vu/` chứa các chuyển trạng thái và thao tác nghiệp vụ có thể tái sử dụng.
- `templates/` và `static/` tạo hai shell giao diện chính: Admin và người thuê/người cư trú.
- `management/commands/` xử lý đồng bộ định kỳ, chẩn đoán toàn vẹn và dữ liệu demo.
- `NhatKyThaoTac`, các model `LichSu*` và snapshot hợp đồng/hóa đơn phục vụ audit.

### Nhóm model chính

| Miền | Model tiêu biểu |
|---|---|
| Cơ sở/phòng | `CoSo`, `Phong`, `HinhAnhPhong` |
| Người dùng/lưu trú | `NguoiThue`, `HoSoCCCD`, `NguoiOCungPhong`, `BaoVeLuuTruHienTai` |
| Đặt phòng/cọc | `DatPhong`, `KhaiBaoNguoiOCungDatPhong`, `ThanhToanCocDatPhong`, `YeuCauHuyDatPhong`, `QuyetToanCocDatPhong` |
| Hợp đồng | `HopDong`, `LichSuHopDong`, `PhienBanHopDong`, `BanChupHopDong`, `PhuLucHopDong`, `YeuCauGiaHanHopDong`, `YeuCauTraPhong` |
| Hóa đơn/tài chính | `HoaDon`, `LichSuThanhToan`, `ChungTuThanhToan`, `ClaimGiaoDichNganHang`, `ChungTuDieuChinhHoaDon`, `DuThuaThanhToanHoaDon` |
| Cộng đồng | `YeuCauGhepNguoi`, `YeuCauNguoiOCung`, `YeuCauOChung`, `YeuCauRoiLuuTruNguoiOCung` |
| Smart Room | `FaceProfile`, `SuKienDongYSinhTracHoc`, `QuyenRaVao`, `LichSuRaVao` |
| Vận hành/audit | `YeuCauSuaChua`, `ThongBao`, `NhatKyThaoTac`, `LichSuTrangThai` |
| payOS | `PayOSPaymentRequest`, `PayOSBankEvent` |

## Cài đặt local

### 1. Yêu cầu

- Windows 10/11 và PowerShell 7 hoặc Windows PowerShell.
- Python tương thích với các phiên bản trong `requirements.txt`; môi trường hiện tại dùng Python 3.14.4.
- MariaDB/MySQL lắng nghe tại `127.0.0.1:3307`.
- Tesseract OCR nếu cần dùng OCR chứng từ.
- Webcam nếu cần chạy luồng Face ID.
- Trình duyệt Chromium của Playwright nếu chạy browser/visual tests.

Các script startup có sẵn giả định WSL distro `Ubuntu-24.04`, MariaDB trong WSL, đường dẫn project `D:\NDT_MOTEL` và một số đường dẫn Python cố định. Nếu máy khác cấu hình này, nên dùng cách chạy thủ công bên dưới hoặc sửa bản sao cấu hình local cho phù hợp.

### 2. Tạo virtual environment

```powershell
Set-Location D:\NDT_MOTEL
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Nếu cần Playwright:

```powershell
python -m playwright install chromium
```

### 3. Chuẩn bị MariaDB

Settings local mặc định mong đợi:

| Thuộc tính | Giá trị |
|---|---|
| Database | `ndt_motel_candidate` |
| User | `ndt_candidate` |
| Host | `127.0.0.1` |
| Port | `3307` |
| SQL mode | `STRICT_TRANS_TABLES` |

Ví dụ tạo database và tài khoản bằng một tài khoản DBA:

```sql
CREATE DATABASE ndt_motel_candidate
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

CREATE USER 'ndt_candidate'@'localhost'
  IDENTIFIED BY '<mat-khau-manh>';

GRANT ALL PRIVILEGES ON ndt_motel_candidate.*
  TO 'ndt_candidate'@'localhost';
```

Không dùng tài khoản `root` cho website và không commit mật khẩu vào repository.

### 4. Khai báo biến môi trường local

Project không tự động đọc file `.env`. Hãy nạp biến vào process PowerShell hoặc dùng cơ chế secret riêng của máy:

```powershell
$env:DJANGO_SETTINGS_MODULE = "motel_management.settings_development"
$env:NDT_SECRET_KEY = "<django-secret-key-random>"
$env:NDT_DB_PASSWORD = "<mat-khau-ndt_candidate>"
$env:PAYOS_ENABLED = "false"
```

Nếu dùng hồ sơ CCCD, cần thêm khóa mã hóa. Giá trị `CCCD_ENCRYPTION_KEYS` là JSON ánh xạ key ID tới khóa AES 32 byte đã mã hóa Base64:

```powershell
$env:CCCD_ENCRYPTION_KEYS = '{"key-2026":"<base64-32-byte-key>"}'
$env:CCCD_ACTIVE_KEY_ID = "key-2026"
```

Không có hai biến này, các thao tác CCCD sẽ fail closed.

### 5. Khởi tạo và chạy

```powershell
python -B manage.py check
python -B manage.py migrate
python -B manage.py createsuperuser
python -B manage.py runserver 127.0.0.1:8000
```

Mở các địa chỉ:

- Website: <http://127.0.0.1:8000/>
- Django Admin: <http://127.0.0.1:8000/admin/>
- Dashboard nghiệp vụ: <http://127.0.0.1:8000/dashboard-admin/>

## Chạy bằng script có sẵn

| Script | Mục đích | Ghi chú |
|---|---|---|
| `START_NDT_MOTEL.ps1` | Chạy website local ổn định | `--noreload`; mặc định tắt payOS |
| `START_NDT_MOTEL_DEV.ps1` | Chạy phát triển | Có autoreload |
| `START_NDT_MOTEL_WEB.ps1` | Chạy web local | Biến thể `--noreload` |
| `START_NDT_MOTEL_ALL.ps1` | Chạy web + tunnel HTTPS | Dùng cloudflared; có thể bật payOS |
| `START_NDT_MOTEL_NGROK.ps1` | Chạy web + ngrok | Dùng cho callback HTTPS/payOS |
| `CHECK_NDT_MOTEL.ps1` | Health check | Check Django, migration và collation |
| `STOP_NDT_MOTEL.ps1` | Dừng process do project tạo | Chỉ dừng process khớp điều kiện an toàn trên cổng 8000/8765 |

Ví dụ:

```powershell
.\START_NDT_MOTEL.ps1
```

Các script này nạp secret đã mã hóa bằng DPAPI từ `%LOCALAPPDATA%\NDT_MOTEL\credentials` và kiểm tra đúng danh tính database trước khi chạy. Chúng không phải installer: không tự tạo virtual environment, user MariaDB, schema hay credential.

## Cấu hình môi trường

### Local/chung

| Biến | Bắt buộc | Ý nghĩa |
|---|---:|---|
| `DJANGO_SETTINGS_MODULE` | Nên đặt | Chọn settings; local nên dùng `motel_management.settings_development` |
| `NDT_SECRET_KEY` | Có | Django secret cho local/test không-production |
| `NDT_DB_PASSWORD` | Có | Mật khẩu MariaDB của `ndt_candidate` |
| `NDT_PUBLIC_HOST` | Khi dùng cloudflared | Chỉ chấp nhận hostname chính xác dạng `*.trycloudflare.com` trong development settings |
| `PRIVATE_CCCD_ROOT` | Không | Ghi đè thư mục CCCD riêng tư |
| `CCCD_ENCRYPTION_KEYS` | Khi dùng CCCD | JSON chứa các khóa AES theo key ID |
| `CCCD_ACTIVE_KEY_ID` | Khi dùng CCCD | Key ID dùng để mã hóa dữ liệu mới |
| `PAYMENT_OCR_TESSERACT_CMD` | Không | Đường dẫn executable Tesseract; hệ thống cũng dò trong `PATH` |
| `PAYMENT_DEMO_TESSERACT_CMD` | Không | Executable cho luồng demo OCR |

### payOS

| Biến | Bắt buộc khi bật | Ý nghĩa |
|---|---:|---|
| `PAYOS_ENABLED` | Có | Chỉ nhận chuỗi `true` hoặc `false` |
| `PAYOS_CLIENT_ID` | Có | Client ID payOS |
| `PAYOS_API_KEY` | Có | API key payOS |
| `PAYOS_CHECKSUM_KEY` | Có | Khóa kiểm tra chữ ký |
| `PAYOS_RETURN_ORIGIN` | Có khi tạo checkout | Origin HTTPS công khai, không kèm path |
| `PAYOS_RECEIVING_ACCOUNT` | Theo cấu hình kênh | Tài khoản nhận tiền đã xác minh |
| `PAYOS_BANK_NAME` | Không | Tên ngân hàng hiển thị |
| `PAYOS_VIRTUAL_ACCOUNT_MODE` | Không | Chế độ tài khoản ảo do startup script kiểm soát |

Khi dùng payOS thật, webhook là:

```text
https://<domain>/webhooks/payos/
```

Không bật payOS chỉ để chạy UI hoặc test thông thường.

## Kiểm thử và kiểm tra hệ thống

### Kiểm tra không thay đổi dữ liệu

Sau khi nạp biến local:

```powershell
python -B manage.py check
python -B manage.py makemigrations --check --dry-run
python -B manage.py showmigrations --plan
python -B manage.py kiem_tra_collation
python -B manage.py kiem_tra_toan_ven_du_lieu
```

Hoặc dùng health-check đã đóng gói:

```powershell
.\CHECK_NDT_MOTEL.ps1
```

### Test suite MariaDB cách ly

Repository có test runner fail-closed dành cho schema `test_ndt_motel`, user `ndt_motel_test`, cổng `3307`. Runner bắt buộc `--keepdb --parallel=1`, kiểm tra đúng database/user/grant và cấm tạo, xóa hoặc clone database.

Trên máy đã có credential đúng trong Windows Credential Manager:

```powershell
python -B -m motel_management.trinh_chay_test_cach_ly core --keepdb --parallel=1
```

Nếu gọi trực tiếp `manage.py test` với `settings_test`, phải tự nạp `NDT_TEST_DB_PASSWORD` và vẫn phải truyền hai cờ bảo vệ trên. Không trỏ settings test vào database website.

Một số browser/visual test là opt-in và cần Chromium/Playwright cùng biến môi trường riêng được khai báo trong từng module test.

### Test tài chính chuyên biệt

Ba module regression tài chính quan trọng có runner riêng cho schema `ndt_phase4_acceptance`. Runner chỉ cho phép đúng ba module đã duyệt và cũng cấm thao tác vòng đời database. Xem:

- `motel_management/trinh_chay_test_tai_chinh_cach_ly.py`
- `motel_management/settings_phase5_acceptance.py`

Không chạy acceptance runner trên database website.

## Các lệnh quản trị

Liệt kê chi tiết option của mỗi lệnh bằng:

```powershell
python manage.py help <ten_lenh>
```

| Lệnh | Công dụng |
|---|---|
| `dong_bo_hop_dong` | Đồng bộ vòng đời hợp đồng, phòng và quyền liên quan |
| `dong_bo_hoa_don_qua_han` | Chuyển hóa đơn chưa trả đã quá hạn |
| `dong_bo_hoa_don_thang` | Preview hoặc tạo/cập nhật draft hóa đơn tháng; không phát hành |
| `tao_draft_hoa_don` | Tạo draft tiền phòng cho kỳ `YYYY-MM` |
| `revoke_expired_access` | Thu hồi quyền ra vào hết điều kiện; hỗ trợ dry-run |
| `kiem_tra_toan_ven_du_lieu` | Chẩn đoán toàn vẹn chỉ đọc |
| `kiem_tra_collation` | Kiểm tra collation MariaDB chỉ đọc |
| `kiem_tra_bao_ve_luu_tru_hien_tai` | Preflight guard lưu trú hiện tại |
| `kiem_tra_cong_no_sau_tra_phong` | Đối chiếu công nợ sau trả phòng |
| `kiem_tra_tra_phong_phase4` | Rà soát luồng trả phòng chỉ đọc |
| `kiem_tra_phase4_toan_he_thong` | Audit Phase 4 toàn hệ thống, không ghi DB |
| `kiem_tra_va_cham_danh_tinh` | Tìm ứng viên trùng danh tính; kết quả không tự chứng minh danh tính |
| `chuan_hoa_phong` | Chuẩn hóa/sửa dữ liệu phòng theo option của lệnh |
| `cau_hinh_dien_demo` | Preview hoặc đổi cấu hình điện demo có xác nhận |
| `quy_doi_gia_phong_1000` | Quy đổi giá một lần; mặc định dry-run |
| `tao_du_lieu_phong_demo` | Preview hoặc tạo phòng demo với `--apply` |
| `setup_room_sample_images` | Gán ảnh mẫu; mặc định chỉ kiểm tra |
| `seed_payos_demo` | Tạo/kiểm tra dữ liệu demo payOS cách ly |

Luôn chạy `python manage.py help ...` và ưu tiên chế độ preview/dry-run trước các command có khả năng ghi dữ liệu.

## Triển khai production

Dùng settings:

```text
motel_management.settings_production
```

Sao chép `.env.example` làm checklist cấu hình, nhưng lưu ý project không tự đọc file `.env`. Secret phải được nạp bởi service manager, container/orchestrator hoặc secret store.

Các biến production bắt buộc:

- `NDT_PRODUCTION_SECRET_KEY`
- `NDT_ALLOWED_HOSTS`
- `NDT_PRODUCTION_DB_NAME`
- `NDT_PRODUCTION_DB_USER`
- `NDT_PRODUCTION_DB_PASSWORD`
- `NDT_PRODUCTION_DB_HOST`
- `NDT_PRODUCTION_DB_PORT`
- `NDT_STATIC_ROOT`
- `NDT_MEDIA_ROOT`
- `NDT_PRIVATE_ROOT`
- `NDT_CSRF_TRUSTED_ORIGINS`

Biến hardening tùy chọn:

- `NDT_TRUSTED_HTTPS_PROXY=true|false`
- `NDT_HSTS_SECONDS` từ `0` đến `31536000`
- `NDT_LOG_LEVEL=INFO|WARNING|ERROR|CRITICAL`

Production settings chủ động từ chối:

- `DEBUG=True`, wildcard host hoặc origin không phải HTTPS.
- Database/user local, test hoặc tài khoản `root`.
- Đường dẫn storage tương đối, chồng lấn nhau hoặc chứa source project.
- Log level không hợp lệ.
- Secret production trùng secret local.

Quy trình tối thiểu trước khi phục vụ request:

```powershell
$env:DJANGO_SETTINGS_MODULE = "motel_management.settings_production"
python -B manage.py check --deploy
python -B manage.py migrate --check
python -B manage.py collectstatic --noinput
```

Production cần reverse proxy HTTPS, WSGI/ASGI server phù hợp, backup database/storage, giám sát log và scheduler cho các lệnh đồng bộ. Django `runserver` không phải web server production.

## Bảo mật và tính toàn vẹn dữ liệu

- Admin và tenant có shell/menu riêng; phân quyền backend không dựa vào CSS/JavaScript.
- Trang tenant truy vấn theo `request.user` và ownership; trang quản trị kiểm tra staff/superuser.
- Các thao tác đổi trạng thái quan trọng dùng POST và CSRF; một số hành vi đọc/khởi tạo cũ còn được nêu trong audit.
- Chứng từ thanh toán, chứng từ danh tính người ở cùng, minh chứng ưu đãi và CCCD dùng private storage không có public URL.
- CCCD chỉ hoạt động khi có keyring và active key; hỗ trợ key ID để luân chuyển khóa.
- Thanh toán có claim giao dịch dùng chung, mã tham chiếu chuẩn hóa, constraint chống trùng và biên nhận bất biến/điều chỉnh bằng chứng từ riêng.
- Hợp đồng lưu snapshot/phiên bản/phụ lục để lịch sử không bị thay đổi theo cấu hình hiện tại.
- Access decision kiểm tra lại quyền trong transaction và ghi lịch sử thay vì xóa audit log.
- Test runner tách media và database test khỏi dữ liệu website.
- `.gitignore` loại secret, DPAPI blob, database local, private uploads, media runtime, log và backup khỏi commit mới.

## Giới hạn hiện tại

### Chỉ nên coi là local/demo cho tới khi hardening production hoàn tất

Cấu hình production đã có nhiều guard, nhưng repository chưa kèm đầy đủ hạ tầng deploy, scheduler, giám sát, chính sách backup/restore và reverse-proxy configuration.

### Face ID chưa thay thế hệ thống kiểm soát cửa vật lý

- Chưa có liveness/anti-spoof đã được kiểm chứng; ảnh in, màn hình hoặc video replay chưa được loại trừ đáng tin cậy.
- Ngưỡng cosine hiện tại chưa được hiệu chỉnh bằng bộ dữ liệu thực tế đủ lớn để công bố FAR/FRR.
- `FaceProfile.anh_dai_dien` hiện vẫn nằm dưới media storage mặc định và embedding nằm trong database; cần private/encrypted storage, retention và key rotation trước khi triển khai thật.
- Chưa có giao thức thiết bị cửa bằng signed short-lived token, nonce và revision chống replay.
- Vì vậy terminal Face ID phải có Admin giám sát và không nên nối trực tiếp tới khóa cửa thật.

### OCR là công cụ hỗ trợ

- OCR không được tự xác nhận hóa đơn/cọc chỉ dựa trên ảnh.
- Chưa có corpus ảnh ngân hàng gán nhãn đủ lớn để công bố độ chính xác.
- Tesseract tiếng Việt và benchmark tải cao phụ thuộc môi trường triển khai.
- Integration/concurrency phải được kiểm chứng trên MariaDB cách ly trước mỗi đợt phát hành quan trọng.

### payOS

- payOS mặc định tắt và cần HTTPS origin/credential thật mới hoạt động.
- Báo cáo nghiệm thu hiện có xác nhận giao dịch/provider và regression, nhưng provenance webhook trực tiếp chưa được chứng minh độc lập bằng log ở lần nghiệm thu được ghi lại.
- Không dùng credential thật trong test và không bật payOS trên database test nếu không có kịch bản acceptance riêng.

### Nợ kỹ thuật/vận hành đáng chú ý

- Một số file view/model lớn; việc tách tiếp phải giữ nguyên route, transaction, ownership và regression behavior.
- Một số helper PowerShell chứa đường dẫn tuyệt đối theo máy phát triển.
- `tools/run_django.ps1` gọi `py -3.12`, trong khi `.venv` hiện tại ghi nhận Python 3.14.4; cần thống nhất interpreter khi chuyển máy.
- Chưa có file `LICENSE`; không nên suy diễn quyền phân phối/tái sử dụng ngoài phạm vi chủ sở hữu cho phép.

## Tài liệu bổ sung

| Tài liệu | Nội dung |
|---|---|
| `docs/BAN_DO_MA_NGUON.md` | Bản đồ URL → view → service → model → template |
| `docs/DANH_SACH_FILE_VA_CHUC_NANG.md` | Kiểm kê file và vai trò lịch sử |
| `docs/PHASE_9A_FINAL_PROJECT_READINESS_AUDIT.md` | Audit sẵn sàng local/demo |
| `docs/PHASE_9C_GRADUATION_DEMO_READINESS.md` | Kịch bản và checklist demo |
| `docs/RUNTIME_ROLE_MENU_AUDIT_20260918.md` | Ma trận menu/route theo vai trò |
| `PHASE03_PAYOS_ACCEPTANCE.md` | Nghiệm thu payOS |
| `PHASE04_OCR_ACCEPTANCE.md` | Nghiệm thu và giới hạn OCR |
| `PHASE05_FACE_ID_ACCEPTANCE.md` | Hardening và trạng thái Face ID |
| `PHASE05_FACE_ID_AUDIT.md` | Audit rủi ro sinh trắc học |
| `docs/UI_ROUTE_SCREEN_MAP_20260926.md` | Bản đồ route/màn hình UI |
| `docs/UI_SYSTEM_CONTINUATION_20260928.md` | Hướng dẫn tiếp tục hệ thống UI |

Các báo cáo phase là bằng chứng theo thời điểm, không tự động thay thế kết quả kiểm thử hiện tại. Trước khi demo hoặc release, luôn chạy lại health check, migration check và test phù hợp trên đúng môi trường cách ly.

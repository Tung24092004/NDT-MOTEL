# Phase 03 PayOS – Nghiệm thu giao dịch hóa đơn

**Ngày nghiệm thu:** 28/11/2026 (+07)  
**Kết luận:** Đối soát giao dịch thực tế và regression PayOS PASS. Nguồn webhook trực tiếp vẫn chưa được chứng minh độc lập bằng log.

## 1. Đối soát giao dịch thực tế

Truy vấn chỉ đọc xác nhận đúng CSDL website `ndt_motel_candidate` trên cổng `3307`. Không sửa dữ liệu website, không tạo QR và không gọi API thay đổi giao dịch.

| Hạng mục | Kết quả |
|---|---|
| PayOS order `775938286170598` / hóa đơn `27` | `paid`, số tiền yêu cầu `5.500 VND`, order và Link ID khớp |
| Trạng thái provider | Một lần gọi `PayOSGateway.status()` chỉ đọc trả `PAID`, đã thanh toán `5.500 VND`, đúng một giao dịch |
| Giao dịch ngân hàng | `FT26334728903855`, `5.500 VND`, lúc `22:26:20 +07` |
| PayOS event | Một event cho order và một event toàn hệ thống theo mã giao dịch; trạng thái `applied`, claim liên kết |
| Claim | Một claim, chiều `inbound`, nguồn `payos` |
| Biên nhận hóa đơn | Một biên nhận `5.500 VND`, không vô hiệu; tổng biên nhận toàn hệ thống theo mã giao dịch là một |
| Trùng lặp | Không thấy claim, event, biên nhận, xác nhận cọc hay chứng từ OCR được chấp nhận trùng mã |
| Hóa đơn | `da_thanh_toan`; đã thu `5.500 VND`; công nợ `0 VND` |
| Cọc demo | Khoản cọc 21 vẫn `da_xac_nhan`, thực nhận `5.000 VND`; không bị thay đổi |

Không có dấu hiệu xác nhận thủ công: event không có reviewer hoặc ghi chú đối soát; biên nhận không có người thực hiện; claim mang nguồn `payos`. `reviewed_at` có giá trị nhưng được luồng tự động `_apply()` đặt khi áp dụng event, vì vậy riêng trường này không phải bằng chứng có người duyệt.

## 2. Webhook trực tiếp và provider polling

- Provider xác nhận giao dịch đã thanh toán bằng truy vấn trạng thái chỉ đọc; truy vấn này không gọi `refresh_provider_status()` và không ghi CSDL.
- Thời điểm tạo event/biên nhận gần như trùng thời điểm giao dịch từ provider.
- Nhật ký dịch vụ hiện có không chứa mã order hoặc mã giao dịch tại thời điểm 22:26. Dữ liệu DB cũng không lưu nguồn truyền tải riêng cho event.
- Webhook và luồng cập nhật từ provider có thể cùng đi qua cơ chế áp dụng event; do đó trạng thái `applied`, `claim.source=payos` và timestamp hiện có không đủ để kết luận event được nhận trực tiếp qua webhook thay vì provider refresh.

**Kết luận provenance:** giao dịch PayOS thực tế được xác nhận; việc webhook trực tiếp là phương thức đã ghi nhận giao dịch vẫn **chưa được chứng minh bằng log độc lập**. Không có dấu vết xác nhận thủ công trong các bản ghi đã kiểm tra.

## 3. Regression PayOS

Regression chạy đúng settings `motel_management.settings_phase5_acceptance` trên `ndt_phase4_acceptance`, user `ndt_phase4_test`, cổng `3307`. Runner giữ `keepdb=True`, `parallel=1` và guard chống thao tác vòng đời CSDL; PayOS thật bị tắt.

Đã chạy đủ hai module [core/tests/test_payos_plan04.py](./core/tests/test_payos_plan04.py) và [core/tests/test_payos_demo_identity.py](./core/tests/test_payos_demo_identity.py), gồm browser check: **38/38 PASS, 0 skipped**, hoàn tất trong 116,338 giây. Django system check không có lỗi; không có migration chờ áp dụng.

Harness lần chạy này không mock `PayOSGateway._client()`. Thay vào đó, HTTP bị chặn tại `httpx.Client.send` và `httpx.AsyncClient.send`, cho phép kiểm tra chữ ký offline trong webhook test nhưng không cho gửi request thật. Không có PayOS credential thật được nạp và không có API PayOS thật nào được gọi.

Lượt trước có năm lỗi do mock `_client()` chặn `PayOSGateway.verify()`; harness hiện tại đã khắc phục đúng phạm vi. Không sửa mã nguồn nghiệp vụ. Regression chạy trên CSDL cách ly, không dùng CSDL website và không tạo giao dịch thật.

## 4. File liên quan đang có thay đổi trong worktree

Các file dưới đây đã có thay đổi hoặc đang untracked trước khi tạo báo cáo này; không file mã nguồn nào được sửa trong lượt nghiệm thu:

- [core/models.py](./core/models.py)
- [core/payos_models.py](./core/payos_models.py)
- [core/dich_vu/claim_giao_dich_ngan_hang.py](./core/dich_vu/claim_giao_dich_ngan_hang.py)
- [core/dich_vu/payos_gateway.py](./core/dich_vu/payos_gateway.py)
- [core/dich_vu/payos_payments.py](./core/dich_vu/payos_payments.py)
- [core/dich_vu/thanh_toan_hoa_don.py](./core/dich_vu/thanh_toan_hoa_don.py)
- [core/management/commands/seed_payos_demo.py](./core/management/commands/seed_payos_demo.py)
- [core/migrations/0070_payos_payment_integrity.py](./core/migrations/0070_payos_payment_integrity.py)
- [core/migrations/0071_payos_active_slot_consistency.py](./core/migrations/0071_payos_active_slot_consistency.py)
- [core/tests/test_payos_demo_identity.py](./core/tests/test_payos_demo_identity.py)
- [core/tests/test_payos_plan04.py](./core/tests/test_payos_plan04.py)
- [core/views_payos.py](./core/views_payos.py)
- [static/js/tenant/payos_payment.js](./static/js/tenant/payos_payment.js)
- [templates/core/tenant/payos_payment.html](./templates/core/tenant/payos_payment.html)
- `PHASE03_PAYOS_ACCEPTANCE.md` — báo cáo được cập nhật trong lượt này.

## 5. Nội dung cập nhật báo cáo đồ án

- Ghi nhận giao dịch ngân hàng thực tế `5.500 VND` cho hóa đơn 27; provider báo `PAID`, công nợ về `0 VND`, và không phát hiện ghi nhận trùng hoặc xác nhận thủ công.
- Phân biệt rõ: provider status được xác minh trực tiếp; log hiện có chưa chứng minh độc lập webhook trực tiếp đã là cơ chế tiếp nhận giao dịch.
- Ghi nhận PayOS regression PASS 38/38, không skip, với chặn mạng tại HTTPX transport; không ghi nhận API PayOS thật được gọi. Provenance webhook trực tiếp vẫn chưa được chứng minh độc lập nên không suy diễn nguồn tiếp nhận từ trạng thái thanh toán.

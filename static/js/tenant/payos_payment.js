(() => {
    const panel = document.querySelector("[data-payos-payment]");
    if (!panel) return;

    const waiting = new Set(["creating", "pending", "review", "late_review"]);
    const messages = {
        creating: ["Đang kiểm tra", "Đang xác minh yêu cầu thanh toán", "Hệ thống đang kiểm tra yêu cầu hiện có. Chưa chuyển tiền khi chưa thấy QR hợp lệ."],
        pending: ["Chờ thanh toán", "Quét mã để thanh toán", "Kiểm tra đúng số tiền và chờ hệ thống xác nhận sau khi chuyển khoản."],
        paid: ["Đã ghi nhận", "Đã ghi nhận thanh toán", "Khoản tiền thực nhận đã được xác minh."],
        partial: ["Thanh toán một phần", "Đã nhận một phần", "Xem số dư và chờ đối soát trước khi chuyển thêm."],
        expired: ["Hết hạn", "Mã thanh toán đã hết hạn", "Nếu đã chuyển tiền, hãy gửi yêu cầu hỗ trợ."],
        cancelled: ["Đã hủy", "Yêu cầu đã hủy", "Nếu đã chuyển tiền, hãy gửi yêu cầu hỗ trợ."],
        refunded: ["Đã hoàn tiền", "Khoản tiền đã được hoàn", "Xem chi tiết đặt phòng hoặc hóa đơn để kiểm tra kết quả."],
        review: ["Cần đối soát", "Giao dịch cần được kiểm tra", "Không chuyển thêm tiền cho đến khi quản lý hoàn tất đối soát."],
        late_review: ["Giao dịch đến muộn", "Giao dịch đến muộn đang chờ đối soát", "Trang sẽ cập nhật sau khi quản lý kiểm tra."],
        late: ["Đã đối soát", "Đã nhận khoản cọc đến muộn", "Khoản tiền này không khôi phục quyền giữ phòng."],
        ready: ["Chưa tạo mã"],
    };
    const outcomes = new Set(["paid", "partial", "late"]);
    const amountFormat = new Intl.NumberFormat("vi-VN");
    const lookup = (name) => panel.querySelector(`[data-${name}]`);
    const label = lookup("payos-label");
    const notice = lookup("payos-connection");
    const recheck = lookup("payos-recheck");
    let timer;
    let controller;
    let stopped = false;
    let delay = 2500;

    function applySnapshot(snapshot) {
        const previous = panel.dataset.state;
        const { state, receipt } = snapshot;
        if (!messages[state]) return;
        if (state === "pending" && previous !== "pending") {
            stop();
            window.location.reload();
            return;
        }
        panel.dataset.state = state;
        const [status, title, copy] = messages[state];
        label.textContent = status;
        if (state !== previous && title) lookup("payos-result-title").textContent = title;
        if (state !== previous && copy) lookup("payos-result-copy").textContent = copy;
        lookup("payos-qr").hidden = state !== "pending";
        lookup("payos-result").hidden = state === "pending";
        lookup("payos-next").hidden = !outcomes.has(state);
        if (recheck) recheck.hidden = true;
        if (receipt) {
            lookup("receipt-amount").textContent = `${amountFormat.format(receipt.amount)} đ`;
            lookup("receipt-time").textContent = receipt.received_at;
            lookup("receipt-reference").textContent = receipt.reference;
            lookup("payos-receipt").hidden = false;
        }
        if (snapshot.due != null) lookup("payos-due").textContent = amountFormat.format(snapshot.due);
        if (snapshot.collected != null) lookup("payos-collected").textContent = `${amountFormat.format(snapshot.collected)} đ`;
        const progress = lookup("payos-progress");
        if (progress && state === "paid") {
            progress.classList.add("is-done");
            progress.removeAttribute("aria-current");
            progress.nextElementSibling?.setAttribute("aria-current", "step");
        }
    }

    function stop() {
        stopped = true;
        clearTimeout(timer);
        controller?.abort();
    }

    function schedule() {
        clearTimeout(timer);
        if (!stopped && !controller && panel.dataset.statusUrl && waiting.has(panel.dataset.state)) {
            timer = setTimeout(poll, document.hidden ? Math.max(delay, 15000) : delay);
        }
    }

    async function poll() {
        if (stopped || controller || !waiting.has(panel.dataset.state)) return;
        controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 8000);
        try {
            const response = await fetch(panel.dataset.statusUrl, {
                credentials: "same-origin", cache: "no-store", signal: controller.signal,
            });
            if (response.status === 403 || response.status === 404) {
                lookup("payos-qr").hidden = true;
                notice.textContent = "Phiên theo dõi đã đóng. Mở lại chi tiết khoản thanh toán để kiểm tra.";
                notice.hidden = false;
                stop();
                return;
            }
            if (!response.ok) throw new Error("Status unavailable");
            applySnapshot(await response.json());
            notice.hidden = true;
            delay = 2500;
        } catch {
            if (!stopped) {
                notice.textContent = "Mất kết nối khi kiểm tra trạng thái. Trang sẽ thử lại, vui lòng chưa chuyển thêm tiền.";
                notice.hidden = false;
                delay = Math.min(delay * 2, 30000);
            }
        } finally {
            clearTimeout(timeout);
            controller = null;
            schedule();
        }
    }

    label.textContent = messages[panel.dataset.state]?.[0] || "";
    if (panel.dataset.state === "paid") applySnapshot({ state: "paid" });
    const qr = lookup("payos-qr").querySelector("img");

    if (qr) {
        const originalUrl = qr.getAttribute("src");
        let imageRetries = 0;
        let imageTimer;

        const imageNotice = document.createElement("p");
        imageNotice.className = "payos-warning";
        imageNotice.setAttribute("role", "status");
        imageNotice.hidden = true;

        const retryButton = document.createElement("button");
        retryButton.type = "button";
        retryButton.className = "payos-button payos-button--quiet";
        retryButton.textContent = "T\u1ea3i l\u1ea1i m\u00e3 QR";
        retryButton.hidden = true;

        lookup("payos-qr").append(imageNotice, retryButton);

        function reloadImage() {
            if (panel.dataset.state !== "pending" || stopped) return;

            const url = new URL(originalUrl, window.location.origin);
            url.searchParams.set("_retry", String(Date.now()));
            qr.src = url.href;
        }

        function handleImageError() {
            if (panel.dataset.state !== "pending" || stopped) return;

            clearTimeout(imageTimer);
            imageNotice.hidden = false;

            if (imageRetries < 3) {
                imageRetries += 1;

                imageNotice.textContent =
                    "\u0110ang t\u1ea3i l\u1ea1i m\u00e3 QR thanh to\u00e1n...";

                imageTimer = setTimeout(
                    reloadImage,
                    1000 * Math.pow(2, imageRetries - 1)
                );
            } else {
                imageNotice.textContent =
                    "Ch\u01b0a t\u1ea3i \u0111\u01b0\u1ee3c QR. Kh\u00f4ng chuy\u1ec3n ti\u1ec1n khi ch\u01b0a c\u00f3 m\u00e3 h\u1ee3p l\u1ec7.";

                retryButton.hidden = false;
            }
        }

        qr.addEventListener("error", handleImageError);

        qr.addEventListener("load", () => {
            clearTimeout(imageTimer);
            imageRetries = 0;
            imageNotice.hidden = true;
            retryButton.hidden = true;
        });

        retryButton.addEventListener("click", () => {
            imageRetries = 0;
            retryButton.hidden = true;
            reloadImage();
        });

        if (qr.complete && qr.naturalWidth === 0) {
            handleImageError();
        }

        window.addEventListener("pagehide", () => {
            clearTimeout(imageTimer);
        });
    }

    document.addEventListener("visibilitychange", schedule);
    window.addEventListener("pagehide", stop);
    window.addEventListener("pageshow", (event) => {
        if (event.persisted) {
            stopped = false;
            schedule();
        }
    });

    async function preparePayment() {
        const form = panel.querySelector("[data-payos-auto-start]");

        if (!form || form.dataset.started === "true") {
            return;
        }

        form.dataset.started = "true";

        const title = lookup("payos-result-title");
        const copy = lookup("payos-result-copy");
        const preparing = lookup("payos-preparing");

        label.textContent = "\u0110ang chu\u1ea9n b\u1ecb";
        title.textContent = "\u0110ang chu\u1ea9n b\u1ecb m\u00e3 QR";
        copy.textContent = "\u0110ang k\u1ebft n\u1ed1i payOS...";

        stop();

        const requestController = new AbortController();

        const timeout = setTimeout(
            () => requestController.abort(),
            20000
        );

        try {
            const response = await fetch(form.action, {
                method: "POST",
                body: new FormData(form),
                credentials: "same-origin",
                cache: "no-store",
                redirect: "follow",
                signal: requestController.signal
            });

            const destination = new URL(
                response.url,
                window.location.origin
            );

            if (
                response.ok &&
                response.redirected &&
                destination.origin === window.location.origin &&
                /^\/thanh-toan\/payos\/[0-9]+\/$/.test(destination.pathname)
            ) {
                window.location.replace(destination.href);
                return;
            }

            throw new Error("Payment not confirmed");

        } catch {
            label.textContent = "C\u1ea7n ki\u1ec3m tra";

            title.textContent =
                "Ch\u01b0a th\u1ec3 hi\u1ec3n th\u1ecb m\u00e3 QR";

            copy.textContent =
                "Vui l\u00f2ng ki\u1ec3m tra l\u1ea1i kho\u1ea3n thanh to\u00e1n.";

            if (preparing) {
                preparing.hidden = true;
            }

            notice.textContent =
                "Kh\u00f4ng chuy\u1ec3n ti\u1ec1n khi ch\u01b0a c\u00f3 m\u00e3 QR h\u1ee3p l\u1ec7.";

            notice.hidden = false;
            if (recheck) recheck.hidden = false;

        } finally {
            clearTimeout(timeout);
        }
    }

    const autoForm = panel.querySelector("[data-payos-auto-start]");

    if (autoForm) {
        const autoDelay = Number(autoForm.dataset.payosAutoDelay || 0);

        if (autoDelay > 0) {
            const autoTimer = setTimeout(
                preparePayment,
                Math.min(autoDelay, 61000)
            );

            window.addEventListener("pagehide", () => {
                clearTimeout(autoTimer);
            }, {once: true});

            window.addEventListener("pageshow", (event) => {
                if (event.persisted) window.location.reload();
            });
        } else {
            preparePayment();
        }
    } else {
        schedule();
    }

    recheck?.addEventListener("click", () => window.location.reload());
})();

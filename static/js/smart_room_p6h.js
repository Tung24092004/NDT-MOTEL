(function () {
    "use strict";

    function csrfToken(root) {
        var input = root.querySelector('[name="csrfmiddlewaretoken"]') || document.querySelector('[name="csrfmiddlewaretoken"]');
        return input ? input.value : "";
    }

    function setBusy(button, busy) {
        if (!button) return;
        if (busy) {
            button.dataset.smartLabel = button.textContent;
            button.textContent = button.dataset.busyLabel || "Đang xử lý…";
            button.disabled = true;
            button.setAttribute("aria-busy", "true");
        } else {
            button.textContent = button.dataset.smartLabel || button.textContent;
            button.disabled = false;
            button.removeAttribute("aria-busy");
        }
    }

    function initSubjectPicker(root) {
        var radios = root.querySelectorAll('[data-smart-subject] input[type="radio"]');
        if (!radios.length) return;
        var tenant = root.querySelector('[data-subject-field="nguoi_thue"]');
        var companion = root.querySelector('[data-subject-field="nguoi_o_cung"]');
        var tenantSelect = tenant && tenant.querySelector("select");
        var companionSelect = companion && companion.querySelector("select");
        var permissionType = root.querySelector('[name="loai_quyen"]');
        function sync() {
            var checked = root.querySelector('[data-smart-subject] input[type="radio"]:checked');
            var isTenant = !checked || checked.value === "nguoi_thue";
            if (tenant) tenant.hidden = !isTenant;
            if (companion) companion.hidden = isTenant;
            if (tenantSelect) { tenantSelect.required = isTenant; if (!isTenant) tenantSelect.value = ""; }
            if (companionSelect) { companionSelect.required = !isTenant; if (isTenant) companionSelect.value = ""; }
            if (permissionType) permissionType.value = isTenant ? "chu_phong" : "nguoi_o_cung";
        }
        radios.forEach(function (radio) { radio.addEventListener("change", sync); });
        sync();
    }

    function initPermissionCreate(root) {
        var form = root.querySelector("[data-permission-create]");
        if (!form) return;
        var room = form.querySelector("[data-permission-room]");
        var subject = form.querySelector("[data-permission-subject]");
        var start = form.querySelector("[data-permission-start]");
        var end = form.querySelector("[data-permission-end]");
        var bound = form.querySelector("[data-permission-bound]");
        var empty = form.querySelector("[data-permission-empty]");
        var data = form.querySelector("[data-permission-data]");
        if (!room || !subject) return;

        function vietnameseDate(value) {
            if (!value) return "—";
            var parts = value.split("-");
            return parts.length === 3 ? parts[2] + "/" + parts[1] + "/" + parts[0] : value;
        }
        function setText(selector, value) {
            var element = form.querySelector(selector);
            if (element) element.textContent = value || "—";
        }
        function clearSummary() {
            if (empty) empty.hidden = false;
            if (data) data.hidden = true;
            if (bound) bound.textContent = "Chọn người được cấp để xem thời hạn hợp lệ.";
        }
        function syncSubjects() {
            var roomId = room.value;
            var options = Array.prototype.slice.call(subject.options);
            subject.value = "";
            var hasCandidates = false;
            options.forEach(function (option, index) {
                if (index === 0) {
                    option.hidden = false;
                    option.textContent = roomId ? "Chọn người được cấp" : "Chọn phòng trước";
                    return;
                }
                var available = option.dataset.roomId === roomId;
                if (available) hasCandidates = true;
                option.hidden = !available;
                option.disabled = !available;
            });
            subject.disabled = !roomId || !hasCandidates;
            var roomOption = room.options[room.selectedIndex];
            subject.options[0].textContent = !roomId ? "Chọn phòng trước" :
                (hasCandidates ? "Chọn người được cấp" : (roomOption.dataset.emptyMessage || "Phòng này hiện không có người đủ điều kiện để cấp quyền."));
            clearSummary();
        }
        function syncSummary() {
            var option = subject.options[subject.selectedIndex];
            if (!option || !option.dataset.roomId) {
                clearSummary();
                return;
            }
            var lower = option.dataset.start;
            var upper = option.dataset.end;
            if (start) {
                start.min = lower;
                start.max = upper;
                if (!start.value || start.value < lower || start.value > upper) start.value = lower;
            }
            if (end) {
                end.min = start && start.value ? start.value : lower;
                end.max = upper;
                end.value = upper;
            }
            if (bound) bound.textContent = "Trong thời hạn hợp đồng và lưu trú hợp lệ: " + vietnameseDate(lower) + " → " + vietnameseDate(upper) + ".";
            setText("[data-summary-name]", option.dataset.name);
            setText("[data-summary-role]", option.dataset.role);
            setText("[data-summary-room]", "Phòng " + option.dataset.room);
            setText("[data-summary-facility]", option.dataset.facility);
            setText("[data-summary-period]", vietnameseDate(start.value || lower) + " → " + vietnameseDate(end.value || upper));
            setText("[data-summary-face]", option.dataset.face);
            setText("[data-summary-consent]", option.dataset.consent);
            if (empty) empty.hidden = true;
            if (data) data.hidden = false;
        }
        room.addEventListener("change", syncSubjects);
        room.addEventListener("input", syncSubjects);
        subject.addEventListener("change", syncSummary);
        if (start) start.addEventListener("change", syncSummary);
        if (end) end.addEventListener("change", syncSummary);
        syncSubjects();
    }

    function initConfirm(form) {
        form.addEventListener("submit", function (event) {
            if (form.dataset.smartConfirmed === "1") return;
            event.preventDefault();
            var submitter = event.submitter;
            var title = form.dataset.smartConfirmTitle || "Xác nhận thao tác?";
            var message = form.dataset.smartConfirmMessage || "Thao tác này sẽ thay đổi trạng thái dữ liệu.";
            if (!window.NDTFoundationDialog || !window.NDTFoundationDialog.confirm) return;
            window.NDTFoundationDialog.confirm({ title: title, message: message, trigger: submitter }).then(function (ok) {
                if (!ok) return;
                form.dataset.smartConfirmed = "1";
                form.requestSubmit(submitter || undefined);
            });
        });
    }

    function initSubmitLock(form) {
        form.addEventListener("submit", function (event) {
            if (event.defaultPrevented) return;
            var button = event.submitter || form.querySelector('button[type="submit"]');
            if (button && !button.disabled) setBusy(button, true);
        });
    }

    function cameraMessage(root, text, state) {
        var status = root.querySelector("[data-camera-status]");
        if (!status) return;
        status.textContent = text;
        status.dataset.state = state || "";
        status.setAttribute("aria-live", state === "error" ? "assertive" : "polite");
    }

    function terminalResult(result, data, state) {
        if (!result || !result.hasAttribute("data-terminal-result")) return;
        var initial = result.querySelector("[data-result-initial]");
        var content = result.querySelector("[data-result-content]");
        var title = result.querySelector("[data-result-title]");
        var message = result.querySelector("[data-result-message]");
        var details = result.querySelector("[data-result-details]");
        var icon = result.querySelector("[data-result-icon]");
        if (state === "initial") {
            initial.hidden = false;
            content.hidden = true;
            result.dataset.state = "initial";
            message.textContent = "";
            message.hidden = true;
            details.replaceChildren();
            return;
        }
        initial.hidden = true;
        content.hidden = false;
        result.dataset.state = state;
        title.textContent = state === "processing" ? "Đang xác thực..." :
            state === "success" && data.loai_su_kien === "vao" ? "ĐƯỢC PHÉP VÀO PHÒNG" :
            state === "success" && data.loai_su_kien === "ra" ? "ĐƯỢC PHÉP RA KHỎI PHÒNG" :
            state === "success" ? "ĐƯỢC PHÉP RA VÀO" :
            state === "denied" ? "TỪ CHỐI RA VÀO" : "Không thể xác thực";
        if (icon) icon.textContent = state === "processing" ? "…" : state === "success" ? "✓" : state === "denied" ? "×" : "!";
        message.textContent = data.message || "";
        message.hidden = !data.message;
        details.replaceChildren();
        var fields = [
            ["Người được nhận diện", data.ten_nguoi],
            ["Phòng", data.phong],
            ["Cơ sở", data.co_so],
            ["Loại quyền", data.loai_quyen],
            ["Chiều ra vào", data.loai_su_kien === "vao" ? "Vào phòng" : data.loai_su_kien === "ra" ? "Ra khỏi phòng" : null],
            ["Cosine similarity (không phải xác suất)", data.score],
            ["Quyền đến ngày", data.quyen_den_ngay]
        ];
        fields.forEach(function (field) {
            if (field[1] === undefined || field[1] === null || field[1] === "") return;
            var row = document.createElement("div");
            var label = document.createElement("dt");
            var value = document.createElement("dd");
            label.textContent = field[0];
            value.textContent = String(field[1]);
            row.append(label, value);
            details.appendChild(row);
        });
    }

    function initCamera(root) {
        var main = root.closest("main");
        var video = root.querySelector("video");
        var canvas = root.querySelector("canvas");
        var start = root.querySelector("[data-camera-start]");
        var stop = root.querySelector("[data-camera-stop]");
        var submit = root.querySelector("[data-camera-submit]");
        var placeholder = root.querySelector("[data-camera-placeholder]");
        var toggleMode = root.hasAttribute("data-camera-toggle-mode");
        var consent = toggleMode && root.closest("main").querySelector("[data-face-consent]");
        var terminal = main.querySelector("[data-terminal-result]");
        var room = main.querySelector("[data-camera-room]");
        var stream = null;
        var processing = false;
        var destroyed = false;
        var observer = null;

        if (terminal) {
            if (room) room.addEventListener("change", function () {
                terminalResult(terminal, {}, "initial");
                if (submit) {
                    submit.disabled = processing ||
                        root.dataset.cameraState !== "ready" ||
                        !room.value ||
                        !!(consent && !consent.checked);
                }
            });
            main.querySelectorAll('[name="loai_su_kien"]').forEach(function (choice) {
                choice.addEventListener("change", function () { terminalResult(terminal, {}, "initial"); });
            });
        }

        function setCameraState(state, message, tone) {
            root.dataset.cameraState = state;
            cameraMessage(root, message, tone || (state === "denied" || state === "error" ? "error" : state === "ready" ? "success" : ""));
            if (consent) consent.disabled = state === "processing";

            if (start) {
                if (toggleMode) {
                    start.hidden = false;
                    start.disabled = state === "opening" || state === "processing" || !!(consent && !consent.checked);
                    start.textContent = state === "opening" ? (start.dataset.busyLabel || "Đang mở…") :
                        (state === "ready" || state === "processing" ? (start.dataset.stopLabel || "Tắt camera") : (start.dataset.startLabel || "Mở camera"));
                    start.setAttribute("aria-pressed", state === "ready" || state === "processing" ? "true" : "false");
                    if (state === "opening") start.setAttribute("aria-busy", "true");
                    else start.removeAttribute("aria-busy");
                } else {
                var startVisible = state !== "ready" && state !== "processing";
                start.hidden = !startVisible;
                start.disabled = state === "opening";
                start.textContent = state === "opening"
                    ? (start.dataset.busyLabel || "Đang mở…")
                    : (state === "idle" ? (start.dataset.startLabel || "Mở camera") : (start.dataset.restartLabel || "Mở lại camera"));
                if (state === "opening") start.setAttribute("aria-busy", "true");
                else start.removeAttribute("aria-busy");
                }
            }
            if (stop) {
                stop.hidden = state !== "ready" && state !== "processing";
                stop.disabled = state !== "ready";
            }
            if (submit) {
                if (!submit.dataset.cameraLabel) submit.dataset.cameraLabel = submit.textContent;
                submit.disabled = state !== "ready" || !!(consent && !consent.checked) || !!(room && !room.value);
                submit.textContent = state === "processing"
                    ? (submit.dataset.busyLabel || "Đang xử lý…")
                    : submit.dataset.cameraLabel;
                if (state === "processing") submit.setAttribute("aria-busy", "true");
                else submit.removeAttribute("aria-busy");
            }
        }

        function stopCamera() {
            var activeStream = stream;
            stream = null;
            if (activeStream && activeStream.getTracks) {
                activeStream.getTracks().forEach(function (track) { track.stop(); });
            }
            if (video) {
                if (typeof video.pause === "function") video.pause();
                video.srcObject = null;
                video.hidden = true;
            }
            if (placeholder) placeholder.hidden = false;
        }

        function handleRuntimeStop() {
            if (!stream || destroyed) return;
            stopCamera();
            setCameraState("error", "Camera đã dừng ngoài dự kiến. Hãy mở lại camera để tiếp tục.", "error");
        }

        if (start) start.addEventListener("click", async function () {
            if (processing || root.dataset.cameraState === "opening") return;
            if (toggleMode && stream) {
                stopCamera();
                setCameraState("stopped", "Camera đã tắt. Bạn có thể mở lại khi sẵn sàng.");
                return;
            }
            if (consent && !consent.checked) return;
            if (!window.isSecureContext || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
                stopCamera();
                setCameraState("error", "Trình duyệt không hỗ trợ camera trong ngữ cảnh hiện tại.", "error");
                return;
            }
            stopCamera();
            setCameraState("opening", "Đang yêu cầu quyền và mở camera…");
            try {
                var nextStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user", width: { ideal: 1280 }, height: { ideal: 720 } }, audio: false });
                if (destroyed || !root.isConnected || (consent && !consent.checked)) {
                    nextStream.getTracks().forEach(function (track) { track.stop(); });
                    if (!destroyed && root.isConnected) setCameraState("idle", "Camera chưa được mở.");
                    return;
                }
                stream = nextStream;
                stream.getTracks().forEach(function (track) {
                    if (track.addEventListener) track.addEventListener("ended", handleRuntimeStop, { once: true });
                });
                video.srcObject = stream;
                await video.play();
                if (placeholder) placeholder.hidden = true;
                video.hidden = false;
                setCameraState("ready", root.closest('[data-smart-screen="face-terminal"]') ? "Camera đã sẵn sàng." : "Camera đã sẵn sàng. Bản xem trước được lật gương; ảnh gửi nhận diện giữ nguyên hướng nguồn.", "success");
            } catch (error) {
                stopCamera();
                if (error && error.name === "NotAllowedError") {
                    setCameraState("denied", "Bạn chưa cấp quyền sử dụng camera.", "error");
                } else {
                    setCameraState("error", "Không thể mở camera. Hãy kiểm tra thiết bị và thử lại.", "error");
                }
            }
        });

        if (consent) consent.addEventListener("change", function () {
            if (!consent.checked && stream) {
                stopCamera();
                setCameraState("stopped", "Camera đã tắt. Hãy đồng ý xử lý dữ liệu khuôn mặt để mở camera.");
            } else {
                setCameraState(root.dataset.cameraState, root.querySelector("[data-camera-status]").textContent);
            }
        });

        if (stop) stop.addEventListener("click", function () {
            if (processing) return;
            stopCamera();
            setCameraState("stopped", "Camera đã dừng. Bạn có thể mở lại khi sẵn sàng.");
            if (start) start.focus();
        });

        if (submit) submit.addEventListener("click", async function () {
            if (processing || !stream || !video.videoWidth) {
                setCameraState(stream ? "ready" : "stopped", "Hãy mở camera và chờ hình ảnh sẵn sàng.", "error");
                return;
            }
            var consent = root.closest("main").querySelector("[data-face-consent]");
            if (consent && !consent.checked) {
                cameraMessage(root, "Bạn cần đồng ý xử lý dữ liệu khuôn mặt.", "error");
                consent.focus();
                return;
            }
            if (room && !room.value) { cameraMessage(root, "Hãy chọn phòng cần xác thực.", "error"); room.focus(); return; }
            processing = true;
            setBusy(submit, true);
            canvas.width = video.videoWidth;
            canvas.height = video.videoHeight;
            canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
            var payload = new FormData();
            payload.append("image", canvas.toDataURL("image/jpeg", 0.9));
            if (consent) payload.append("dong_y_du_lieu_khuon_mat", "1");
            if (room) payload.append("phong", room.value);
            var eventType = root.closest("main").querySelector('[name="loai_su_kien"]:checked');
            if (eventType) payload.append("loai_su_kien", eventType.value);
            setCameraState("processing", terminal ? "Đang xác thực…" : "Đang xử lý dữ liệu nhận diện…");
            terminalResult(terminal, {}, "processing");
            try {
                var controller = new AbortController();
                var timer = window.setTimeout(function () { controller.abort(); }, 30000);
                var response = await fetch(root.dataset.endpoint, { method: "POST", body: payload, headers: { "X-CSRFToken": csrfToken(root.closest("main")) }, signal: controller.signal });
                window.clearTimeout(timer);
                var data = await response.json();
                var granted = data.duoc_phep === true || data.access === "granted" || (data.success === true && root.dataset.mode === "enroll");
                var resultState = granted ? "success" : data.access === "error" ? "error" : "denied";
                var resultMessage = data.message || (granted ? "Thao tác thành công." : "Không thể xác thực khuôn mặt.");
                setCameraState("ready", resultMessage, granted ? "success" : "error");
                var result = terminal || main.querySelector("[data-camera-result]");
                if (terminal) terminalResult(terminal, data, resultState);
                else if (result) { result.hidden = false; result.dataset.state = granted ? "success" : "error"; result.textContent = data.message || (granted ? "Đã cho phép truy cập." : "Truy cập bị từ chối."); }
                if (response.ok && data.success && root.dataset.mode === "enroll") window.setTimeout(function () { window.location.reload(); }, 900);
            } catch (error) {
                stopCamera();
                setCameraState("error", error && error.name === "AbortError" ? "Yêu cầu quá thời gian. Vui lòng thử lại." : "Không thể kết nối dịch vụ xác thực.", "error");
                terminalResult(terminal, {}, "error");
            } finally {
                processing = false;
                if (root.dataset.cameraState === "processing") {
                    setCameraState(stream ? "ready" : "error", stream ? "Camera đã sẵn sàng." : "Camera đã dừng ngoài dự kiến.", stream ? "success" : "error");
                }
            }
        });

        if (video) video.addEventListener("error", handleRuntimeStop);

        function teardownCamera() {
            destroyed = true;
            if (observer) observer.disconnect();
            stopCamera();
        }

        window.addEventListener("pagehide", teardownCamera, { once: true });
        if (window.MutationObserver && document.documentElement) {
            observer = new MutationObserver(function () {
                if (!root.isConnected) teardownCamera();
            });
            observer.observe(document.documentElement, { childList: true, subtree: true });
        }
        setCameraState("idle", "Camera chưa được mở.");
    }

    document.addEventListener("DOMContentLoaded", function () {
        var moduleRoot = document.querySelector(".ndt-smart-room-management");
        if (!moduleRoot) return;
        initSubjectPicker(moduleRoot);
        initPermissionCreate(moduleRoot);
        moduleRoot.querySelectorAll("form[data-smart-confirm]").forEach(initConfirm);
        moduleRoot.querySelectorAll('form[method="post"]:not([data-camera-form])').forEach(initSubmitLock);
        moduleRoot.querySelectorAll("[data-smart-camera]").forEach(initCamera);
    });
}());

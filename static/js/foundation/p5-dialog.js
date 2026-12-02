(function () {
    "use strict";

    if (window.NDTFoundationDialog) return;
    var state = null;
    var detail = null;

    function root() {
        var dialog = document.querySelector("[data-ndt-f5-dialog]");
        if (dialog && dialog.parentElement !== document.body) {
            document.body.appendChild(dialog);
        }
        return dialog;
    }

    function focusable(dialog) {
        return Array.prototype.slice.call(dialog.querySelectorAll(
            'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
        )).filter(function (element) {
            return element.getClientRects().length && !element.closest("[hidden], [inert]");
        });
    }

    function restoreFocus(previousFocus) {
        if (previousFocus && typeof previousFocus.focus === "function") {
            previousFocus.focus({ preventScroll: true });
        }
    }

    function keepTabInside(event, dialog) {
        if (event.key !== "Tab") return;
        var items = focusable(dialog);
        if (!items.length) {
            event.preventDefault();
            return;
        }
        var first = items[0];
        var last = items[items.length - 1];
        if (event.shiftKey && document.activeElement === first) {
            event.preventDefault();
            last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
            event.preventDefault();
            first.focus();
        }
    }

    function close(result) {
        if (!state) return;
        var closing = state;
        state = null;
        closing.dialog.hidden = true;
        document.removeEventListener("keydown", closing.onKeydown);
        closing.background.forEach(function (element) { element.inert = false; });
        document.body.style.overflow = closing.bodyOverflow;
        restoreFocus(closing.previousFocus);
        window.setTimeout(function () { closing.resolve(Boolean(result)); }, 0);
    }

    function confirm(options) {
        options = options || {};
        var dialog = root();
        if (!dialog) {
            return Promise.resolve(false);
        }
        if (state || detail || document.querySelector("dialog[open]")) {
            return Promise.resolve(false);
        }

        var title = dialog.querySelector("[data-ndt-f5-dialog-title]");
        var message = dialog.querySelector("[data-ndt-f5-dialog-message]");
        var confirmButton = dialog.querySelector("[data-ndt-f5-dialog-confirm]");
        var cancelButtons = dialog.querySelectorAll("[data-ndt-f5-dialog-cancel]");
        var previousFocus = options.trigger && typeof options.trigger.focus === "function"
            ? options.trigger
            : document.activeElement;

        title.textContent = options.title || "Xác nhận thao tác";
        message.textContent = options.message || "Bạn có chắc muốn tiếp tục?";
        confirmButton.textContent = options.confirmLabel || "Xác nhận";
        confirmButton.className = "ndt-f5-button " + (
            options.danger === false ? "ndt-f5-button--primary" : "ndt-f5-button--danger"
        );
        dialog.hidden = false;

        return new Promise(function (resolve) {
            function onKeydown(event) {
                if (event.key === "Escape") {
                    event.preventDefault();
                    close(false);
                    return;
                }
                keepTabInside(event, dialog);
            }

            state = {
                dialog: dialog,
                resolve: resolve,
                previousFocus: previousFocus,
                onKeydown: onKeydown,
                bodyOverflow: document.body.style.overflow,
                background: Array.from(document.body.children).filter(function (element) {
                    return element !== dialog && !element.inert;
                }),
            };
            state.background.forEach(function (element) { element.inert = true; });
            document.body.style.overflow = "hidden";
            document.addEventListener("keydown", onKeydown);
            confirmButton.onclick = function () { close(true); };
            Array.prototype.forEach.call(cancelButtons, function (button) {
                button.onclick = function () { close(false); };
            });
            var initial = options.danger === false ? confirmButton : dialog.querySelector("button[data-ndt-f5-dialog-cancel]");
            (initial || confirmButton).focus();
        });
    }

    function openDetail(trigger) {
        var dialog = document.querySelector("[data-ndt-f5-window]");
        if (!dialog || typeof dialog.showModal !== "function" || trigger.origin !== window.location.origin) return false;
        if (dialog.open) return true;
        if (state || document.querySelector("dialog[open]")) return true;
        if (detail) {
            dialog.addEventListener("close", function () {
                window.setTimeout(function () { openDetail(trigger); }, 0);
            }, { once: true });
            return true;
        }

        var body = dialog.querySelector("[data-ndt-f5-window-body]");
        var title = dialog.querySelector("[data-ndt-f5-window-title]");
        var defaultTitle = title.textContent;
        var link = dialog.querySelector("[data-ndt-f5-window-link]");
        var closer = dialog.querySelector("[data-ndt-f5-window-close]");
        var request = new AbortController();
        var overflow = document.body.style.overflow;
        var timeout = window.setTimeout(function () { request.abort(); }, 8000);
        link.href = trigger.href;
        link.hidden = false;
        function showMessage(message, role) {
            var status = document.createElement("p");
            status.setAttribute("role", role);
            status.textContent = message;
            body.replaceChildren(status);
        }
        showMessage("Đang tải chi tiết…", "status");
        body.setAttribute("aria-busy", "true");
        body.scrollTop = 0;
        detail = request;
        document.body.style.overflow = "hidden";
        closer.onclick = function () { dialog.close(); };
        function onKeydown(event) { keepTabInside(event, dialog); }
        dialog.addEventListener("keydown", onKeydown);
        dialog.addEventListener("close", function () {
            detail = null;
            request.abort();
            dialog.removeEventListener("keydown", onKeydown);
            window.clearTimeout(timeout);
            body.replaceChildren();
            body.removeAttribute("aria-busy");
            title.textContent = defaultTitle;
            document.body.style.overflow = overflow;
            restoreFocus(trigger);
        }, { once: true });
        dialog.showModal();
        closer.focus();

        fetch(trigger.href, { credentials: "same-origin", signal: request.signal })
            .then(function (response) {
                if (!response.ok || response.redirected) throw new Error("Detail unavailable");
                return response.text();
            })
            .then(function (html) {
                if (request.signal.aborted || !dialog.open) return;
                var page = new DOMParser().parseFromString(html, "text/html");
                var content = page.querySelector("[data-ndt-f5-detail]");
                if (content) {
                    title.textContent = content.dataset.ndtF5DetailHeading || defaultTitle;
                    body.replaceChildren(content);
                } else showMessage("Không có nội dung chi tiết.", "status");
            })
            .catch(function () {
                if (detail === request && dialog.open) showMessage("Không tải được chi tiết. Bạn có thể mở trang đầy đủ.", "alert");
            })
            .finally(function () {
                window.clearTimeout(timeout);
                if (detail === request && dialog.open) body.removeAttribute("aria-busy");
            });
        return true;
    }

    window.NDTFoundationDialog = { confirm: confirm, close: close, openDetail: openDetail };

    var submitting = new WeakMap();
    document.addEventListener("submit", async function (event) {
        var form = event.target;
        if (event.defaultPrevented || !form.matches("form[data-ndt-f5-confirm-submit]")) return;
        if (submitting.get(form) === "confirmed") {
            if (event.submitter) event.submitter.dataset.keepEnabled = "true";
            submitting.set(form, "submitted");
            return;
        }
        event.preventDefault();
        if (submitting.has(form)) return;
        var submitter = event.submitter;
        submitting.set(form, "pending");
        var accepted = await confirm({
            title: form.dataset.confirmTitle,
            message: form.dataset.confirmMessage,
            trigger: submitter,
        });
        submitting.delete(form);
        if (accepted && form.isConnected && form.reportValidity()) {
            submitting.set(form, "confirmed");
            form.requestSubmit(submitter || undefined);
            if (submitting.get(form) === "confirmed") submitting.delete(form);
        }
    }, true);
    window.addEventListener("pageshow", function (event) {
        if (event.persisted) submitting = new WeakMap();
    });

    document.addEventListener("click", function (event) {
        if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        var link = event.target.closest("a[data-ndt-f5-detail-link]");
        var row = event.target.closest("[data-ndt-f5-detail-row]");
        if (!link && row && !window.getSelection().toString() &&
                !event.target.closest("a, button, input, select, textarea, label, summary, [contenteditable]")) {
            link = row.querySelector("a[data-ndt-f5-detail-link]");
        }
        if (link && openDetail(link)) {
            event.preventDefault();
            return;
        }
        var trigger = event.target.closest("[data-ndt-f5-dialog-open]");
        if (!trigger) return;
        event.preventDefault();
        confirm({
            title: trigger.dataset.dialogTitle,
            message: trigger.dataset.dialogMessage,
            confirmLabel: trigger.dataset.dialogConfirmLabel,
            danger: trigger.dataset.dialogDanger !== "false",
            trigger: trigger,
        });
    });

    var backdropDialog = document.querySelector("[data-ndt-f5-window-backdrop-close]");
    if (backdropDialog) {
        backdropDialog.addEventListener("click", function (event) {
            if (event.target !== backdropDialog) return;
            var bounds = backdropDialog.getBoundingClientRect();
            if (event.clientX < bounds.left || event.clientX > bounds.right ||
                    event.clientY < bounds.top || event.clientY > bounds.bottom) {
                backdropDialog.close();
            }
        });
    }
}());

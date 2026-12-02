(function () {
    "use strict";

    function bindPasswordToggles(root) {
        root.querySelectorAll("[data-password-toggle]").forEach(function (button) {
            button.addEventListener("click", function () {
                const input = document.getElementById(
                    button.dataset.passwordToggle
                );

                if (!input) return;

                const reveal = input.type === "password";

                input.type = reveal ? "text" : "password";
                button.textContent = reveal ? "Ẩn" : "Hiện";

                button.setAttribute(
                    "aria-label",
                    reveal ? "Ẩn mật khẩu" : "Hiện mật khẩu"
                );

                button.setAttribute(
                    "aria-pressed",
                    String(reveal)
                );
            });
        });
    }

    function bindSubmitLocks(root, selector) {
        root.querySelectorAll(selector).forEach(function (form) {
            form.addEventListener("submit", function (event) {
                if (
                    event.defaultPrevented ||
                    !form.checkValidity() ||
                    form.dataset.authSubmitting === "true"
                ) {
                    if (form.dataset.authSubmitting === "true") {
                        event.preventDefault();
                    }

                    return;
                }

                form.dataset.authSubmitting = "true";

                const button =
                    event.submitter ||
                    form.querySelector('button[type="submit"]');

                if (!button) return;

                button.dataset.originalLabel = button.textContent;

                button.textContent =
                    button.dataset.submittingLabel ||
                    "Đang xử lý…";

                button.disabled = true;
                button.setAttribute("aria-busy", "true");
            });
        });
    }

    window.ndtAuthFoundation = {
        bindPasswordToggles: bindPasswordToggles,
        bindSubmitLocks: bindSubmitLocks
    };
}());
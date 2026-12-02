(function () {
    "use strict";

    function markSubmitting(form, submitter) {
        if (form.dataset.submitting === "true") return false;
        form.dataset.submitting = "true";
        if (submitter) {
            submitter.setAttribute("aria-busy", "true");
        }
        return true;
    }

    function attachConfirmation(form) {
        form.addEventListener("submit", function (event) {
            if (form.dataset.confirmed === "true") {
                event.stopPropagation();
                if (!markSubmitting(form, event.submitter)) event.preventDefault();
                return;
            }
            event.preventDefault();
            var submitter = event.submitter;
            window.NDTFoundationDialog.confirm({
                title: form.dataset.dialogTitle,
                message: form.dataset.dialogMessage,
                confirmLabel: form.dataset.dialogConfirmLabel,
                danger: form.dataset.dialogDanger !== "false",
                trigger: submitter || form,
            }).then(function (confirmed) {
                if (!confirmed) return;
                form.dataset.confirmed = "true";
                form.requestSubmit(submitter && submitter.form === form ? submitter : undefined);
            });
        });
    }

    function digitsOnly(value) {
        return value.replace(/\D/g, "");
    }

    function formatVnd(digits) {
        return digits.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
    }

    function attachVndMoneyInput(display) {
        var raw = document.getElementById(display.dataset.vndMoneyRaw);
        if (!raw) return;

        function sync() {
            var digits = digitsOnly(display.value);
            display.value = formatVnd(digits);
            raw.value = digits;
        }

        display.addEventListener("input", sync);
        display.form.addEventListener("submit", sync);
        sync();
    }

    document.addEventListener("DOMContentLoaded", function () {
        document.querySelectorAll("[data-vnd-money-display]").forEach(attachVndMoneyInput);
        if (window.NDTFoundationDialog) {
            document.querySelectorAll("[data-invoice-confirm]").forEach(attachConfirmation);
        }
        document.querySelectorAll(".ndt-invoice-management form:not([data-invoice-confirm])").forEach(function (form) {
            form.addEventListener("submit", function (event) {
                event.stopPropagation();
                if (!markSubmitting(form, event.submitter)) event.preventDefault();
            });
        });

        document.querySelectorAll("[data-invoice-bulk-form]").forEach(function (form) {
            var checkboxes = Array.prototype.slice.call(form.querySelectorAll("[data-invoice-select]"));
            var bar = form.querySelector("[data-invoice-bulk-bar]");
            var label = form.querySelector("[data-invoice-selected-label]");
            var submit = form.querySelector("[data-invoice-bulk-submit]");
            if (!bar || !label || !submit) return;

            function updateBulkAction() {
                var count = checkboxes.filter(function (checkbox) { return checkbox.checked; }).length;
                bar.hidden = count === 0;
                label.textContent = "Đã chọn " + count + " hóa đơn";
                submit.textContent = "Xác nhận & gửi " + count + " hóa đơn";
                submit.disabled = count === 0;
            }

            checkboxes.forEach(function (checkbox) {
                checkbox.addEventListener("change", updateBulkAction);
            });
            updateBulkAction();
        });
    });
}());

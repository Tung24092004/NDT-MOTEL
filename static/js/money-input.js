(function () {
    "use strict";

    function digits(value) {
        return String(value || "").replace(/\D/g, "");
    }

    function format(value) {
        const raw = digits(value);
        return raw ? Number(raw).toLocaleString("vi-VN") : "";
    }

    function caretForDigitOffset(value, digitOffset) {
        let seen = 0;

        for (let index = 0; index < value.length; index += 1) {
            if (/\d/.test(value[index])) {
                seen += 1;
            }

            if (seen >= digitOffset) {
                return index + 1;
            }
        }

        return value.length;
    }

    const selector = [
        "[data-money-input]",
        "#gia_max",
        "#gia_thue",
        "#tien_coc_mac_dinh",
        "#tien_dien_moi_so",
        "#tien_nuoc_moi_khoi",
        "#phi_dich_vu",
        "#tien_coc",
        "#tien_thue_thang",
        "#tien_phat_tre_han",
        "#chi_phi",
        "#deposit-actual-amount",
        "#tien_phong",
        "#don_gia_dien",
        "#tien_nuoc",
        "#tien_dich_vu",
        "#phi_khac"
    ].join(",");

    function enhance(input) {
        if (input.dataset.moneyReady === "true") {
            return;
        }

        input.dataset.moneyReady = "true";
        input.classList.add("ndt-money-input");

        if (
            input instanceof HTMLInputElement &&
            input.type === "number"
        ) {
            input.type = "text";
        }

        input.inputMode = "numeric";

        input.addEventListener("input", function () {
            const digitOffset = digits(
                input.value.slice(
                    0,
                    input.selectionStart || 0
                )
            ).length;

            input.value = format(input.value);

            const caret = caretForDigitOffset(
                input.value,
                digitOffset
            );

            input.setSelectionRange(caret, caret);
        });

        input.value = format(input.value);
    }

    function init() {
        document
            .querySelectorAll(selector)
            .forEach(enhance);

        document
            .querySelectorAll("form")
            .forEach(function (form) {
                form.addEventListener("submit", function () {
                    form
                        .querySelectorAll(".ndt-money-input")
                        .forEach(function (input) {
                            input.value = digits(input.value);
                        });
                });
            });
    }

    if (document.readyState === "loading") {
        document.addEventListener(
            "DOMContentLoaded",
            init,
            { once: true }
        );
    } else {
        init();
    }
}());
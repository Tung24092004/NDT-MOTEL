(function () {
    "use strict";

    function enhanceDurationSelectors() {
        document.querySelectorAll("[data-duration-select]").forEach(function (select) {
            if (select.dataset.durationReady === "true") {
                return;
            }

            const selected = select.dataset.selected || select.value;
            const quickMonths = new Set([1, 2, 3, 6, 12]);
            const quick = document.createElement("optgroup");
            quick.label = "Lựa chọn nhanh";
            const other = document.createElement("optgroup");
            other.label = "Thời hạn khác";

            for (let months = 1; months <= 36; months += 1) {
                const option = new Option(
                    months + " tháng",
                    String(months),
                    false,
                    String(months) === selected
                );
                (quickMonths.has(months) ? quick : other).appendChild(option);
            }

            select.appendChild(quick);
            select.appendChild(other);
            select.dataset.durationReady = "true";
        });
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", enhanceDurationSelectors, {once: true});
    } else {
        enhanceDurationSelectors();
    }
}());

(function () {
    "use strict";

    var formatter = new Intl.NumberFormat("vi-VN", {
        maximumFractionDigits: 1
    });

    function readJson(elementId) {
        var element = document.getElementById(elementId);
        if (!element) {
            return null;
        }

        try {
            return JSON.parse(element.textContent);
        } catch (error) {
            return null;
        }
    }

    function toThousandDong(value) {
        return Number(value) / 1000;
    }

    function formatThousandDong(value) {
        return formatter.format(toThousandDong(value)) + " nghìn đồng";
    }

    function formatDateInput(date) {
        var year = date.getFullYear();
        var month = String(date.getMonth() + 1).padStart(2, "0");
        var day = String(date.getDate()).padStart(2, "0");
        return year + "-" + month + "-" + day;
    }

    function getQuickRange(rangeName) {
        var today = new Date();
        var start = new Date(today.getFullYear(), today.getMonth(), today.getDate());
        var end = new Date(start);

        if (rangeName === "7-days") {
            start.setDate(start.getDate() - 6);
        } else if (rangeName === "current-month") {
            start = new Date(today.getFullYear(), today.getMonth(), 1);
        } else if (rangeName === "previous-month") {
            start = new Date(today.getFullYear(), today.getMonth() - 1, 1);
            end = new Date(today.getFullYear(), today.getMonth(), 0);
        } else if (rangeName === "3-months") {
            start = new Date(today.getFullYear(), today.getMonth() - 2, 1);
        } else {
            return null;
        }

        return {
            start: formatDateInput(start),
            end: formatDateInput(end)
        };
    }

    function bindQuickRanges() {
        var form = document.querySelector("[data-revenue-filter-form]");
        var fromInput = document.getElementById("revenue-from");
        var toInput = document.getElementById("revenue-to");
        var buttons = document.querySelectorAll("[data-revenue-range]");

        if (!form || !fromInput || !toInput || !buttons.length) {
            return;
        }

        function updateActiveRange() {
            buttons.forEach(function (button) {
                var range = getQuickRange(button.getAttribute("data-revenue-range"));
                var isActive = Boolean(
                    range &&
                    fromInput.value === range.start &&
                    toInput.value === range.end
                );

                button.classList.toggle("is-active", isActive);
                button.setAttribute("aria-pressed", String(isActive));
            });
        }

        buttons.forEach(function (button) {
            button.addEventListener("click", function () {
                var range = getQuickRange(button.getAttribute("data-revenue-range"));
                if (!range) {
                    return;
                }

                fromInput.value = range.start;
                toInput.value = range.end;
                updateActiveRange();
                form.requestSubmit();
            });
        });

        fromInput.addEventListener("change", updateActiveRange);
        toInput.addEventListener("change", updateActiveRange);
        updateActiveRange();
    }

    function renderRevenueChart(rows) {
        var target = document.querySelector("[data-revenue-chart]");
        var axis = document.querySelector("[data-revenue-axis]");

        if (!target || !axis || !rows || !rows.length) {
            return;
        }

        var maximum = Math.max.apply(null, rows.map(function (item) {
            return Number(item.value);
        }));

        if (maximum <= 0) {
            return;
        }

        [100, 75, 50, 25, 0].forEach(function (percent) {
            var label = document.createElement("span");
            var axisValue = maximum * percent / 100;
            label.textContent = formatter.format(toThousandDong(axisValue));
            axis.appendChild(label);
        });

        rows.forEach(function (item) {
            var rawValue = Number(item.value);
            var column = document.createElement("div");
            var barArea = document.createElement("div");
            var bar = document.createElement("div");
            var value = document.createElement("span");
            var label = document.createElement("span");
            var description = item.label + ": " + formatThousandDong(rawValue);

            column.className = "revenue-chart__item";
            barArea.className = "revenue-chart__bar-area";
            bar.className = "revenue-chart__bar";
            value.className = "revenue-chart__value";
            label.className = "revenue-chart__label";

            bar.style.height = rawValue > 0
                ? Math.max(2, rawValue / maximum * 100) + "%"
                : "0";
            bar.title = description;
            bar.setAttribute("aria-label", description);
            bar.setAttribute("tabindex", "0");
            value.textContent = formatter.format(toThousandDong(rawValue));
            label.textContent = item.label;

            barArea.appendChild(bar);
            column.appendChild(barArea);
            column.appendChild(value);
            column.appendChild(label);
            target.appendChild(column);
        });
    }

    if (!document.querySelector("[data-revenue-report]")) {
        return;
    }

    bindQuickRanges();
    renderRevenueChart(readJson("revenue-chart-data"));
}());

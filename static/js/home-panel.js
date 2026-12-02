(function () {
    "use strict";

    function initHomeTools() {
        const root = document.querySelector("[data-home-tools]");

        if (!root || root.dataset.tabsReady === "true") {
            return;
        }

        const tabs = Array.from(root.querySelectorAll('[role="tab"]'));
        const panels = Array.from(root.querySelectorAll('[role="tabpanel"]'));

        if (!tabs.length || tabs.length !== panels.length) {
            return;
        }

        function activate(index, moveFocus) {
            const normalized = (index + tabs.length) % tabs.length;

            tabs.forEach(function (tab, tabIndex) {
                const active = tabIndex === normalized;
                tab.classList.toggle("is-active", active);
                tab.setAttribute("aria-selected", String(active));
                tab.tabIndex = active ? 0 : -1;
            });

            panels.forEach(function (panel, panelIndex) {
                const active = panelIndex === normalized;
                panel.classList.toggle("is-active", active);
                panel.hidden = !active;
                panel.inert = !active;
            });

            if (moveFocus) {
                tabs[normalized].focus();
            }
        }

        tabs.forEach(function (tab, index) {
            tab.addEventListener("click", function () {
                activate(index, false);
            });

            tab.addEventListener("keydown", function (event) {
                const targets = {
                    ArrowRight: index + 1,
                    ArrowDown: index + 1,
                    ArrowLeft: index - 1,
                    ArrowUp: index - 1,
                    Home: 0,
                    End: tabs.length - 1,
                };

                if (!(event.key in targets)) {
                    return;
                }

                event.preventDefault();
                activate(targets[event.key], true);
            });
        });

        root.dataset.tabsReady = "true";
        activate(0, false);
    }

    function initRoomSearch() {
        const form = document.querySelector("[data-room-search]");
        if (!form || form.dataset.enhanced === "true") {
            return;
        }

        const duration = form.querySelector("[data-duration-select]");
        const selectedDuration = duration ? duration.dataset.selected : "";
        const price = null; // Formatting is now provided by shared money-input.js.

        if (duration) {
            const quickMonths = new Set([1, 2, 3, 6, 12]);
            const quick = document.createElement("optgroup");
            quick.label = "Lựa chọn nhanh";
            const other = document.createElement("optgroup");
            other.label = "Thời hạn khác";
            for (let months = 1; months <= 36; months += 1) {
                const option = new Option(months + " tháng", String(months), false, String(months) === selectedDuration);
                (quickMonths.has(months) ? quick : other).appendChild(option);
            }
            duration.appendChild(quick);
            duration.appendChild(other);
        }

        if (price) {
            function digitsOnly(value) {
                return value.replace(/\D/g, "");
            }

            function formatPrice() {
                const raw = digitsOnly(price.value);
                price.value = raw ? Number(raw).toLocaleString("vi-VN") + " ₫" : "";
            }

            price.addEventListener("focus", function () {
                price.value = digitsOnly(price.value);
            });
            price.addEventListener("blur", formatPrice);
            form.addEventListener("submit", function () {
                price.value = digitsOnly(price.value);
            });
            formatPrice();
        }

        form.dataset.enhanced = "true";
    }

    function initHomeActionForms() {
        document.querySelectorAll("[data-home-action-form]").forEach(function (form) {
            if (form.dataset.enhanced === "true") {
                return;
            }

            const select = form.querySelector("[data-home-action-select]");
            if (!select) {
                return;
            }

            form.addEventListener("submit", function (event) {
                const target = select.value;
                if (!target) {
                    return;
                }

                event.preventDefault();
                window.location.assign(target);
            });
            form.dataset.enhanced = "true";
        });
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", function () {
            initHomeTools();
            initRoomSearch();
            initHomeActionForms();
        }, {once: true});
    } else {
        initHomeTools();
        initRoomSearch();
        initHomeActionForms();
    }
}());

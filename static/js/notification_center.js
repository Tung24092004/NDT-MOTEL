(function () {
    "use strict";

    const pollUrl = window.NDT_NOTIFICATION_POLL_URL;
    if (!pollUrl) return;

    const triggerSelector = [
        '.ndt-topbar-actions a[href*="thong-bao"]',
        '.header-actions a[href*="thong-bao"]'
    ].join(',');
    const triggers = Array.from(document.querySelectorAll(triggerSelector));
    if (!triggers.length) return;

    const inboxUrl = triggers[0].href;
    let items = [];
    let activeTab = "all";
    let lastTrigger = null;

    const panel = document.createElement("section");
    panel.className = "ndt-notification-popover";
    panel.hidden = true;
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-modal", "true");
    panel.setAttribute("aria-labelledby", "ndtNotificationPanelTitle");
    panel.innerHTML = [
        '<header class="ndt-notification-popover__header">',
        '<div class="ndt-notification-popover__title-row">',
        '<h2 class="ndt-notification-popover__title" id="ndtNotificationPanelTitle">Thông báo</h2>',
        '<button class="ndt-notification-popover__close" type="button" aria-label="Đóng thông báo">×</button>',
        '</div>',
        '<div class="ndt-notification-popover__tabs" role="tablist" aria-label="Lọc thông báo">',
        '<button class="ndt-notification-popover__tab is-active" type="button" role="tab" data-notice-tab="all" aria-selected="true">Tất cả</button>',
        '<button class="ndt-notification-popover__tab" type="button" role="tab" data-notice-tab="unread" aria-selected="false">Chưa đọc</button>',
        '</div>',
        '</header>',
        '<div class="ndt-notification-popover__body" data-notice-body></div>'
    ].join("");
    document.body.appendChild(panel);

    const body = panel.querySelector("[data-notice-body]");
    const closeButton = panel.querySelector(".ndt-notification-popover__close");

    function csrfToken() {
        const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
        return match ? decodeURIComponent(match[1]) : "";
    }

    function updateBadges(count) {
        document.querySelectorAll("[data-notification-badge]").forEach(function (badge) {
            badge.hidden = count <= 0;
            badge.textContent = count > 99 ? "99+" : String(count || "");
            if (count > 0) badge.setAttribute("aria-label", count + " thông báo chưa đọc");
            else badge.removeAttribute("aria-label");
        });
    }

    function typeMark(item) {
        const marks = { dat_phong: "ĐP", hop_dong: "HĐ", thanh_toan: "TT", bao_tri: "BT", chinh_sach: "CS", smart_room: "SR" };
        return marks[item.loai] || "HT";
    }

    function relativeTime(item) {
        const createdAt = Date.parse(item.thoi_gian_iso || "");
        if (!Number.isFinite(createdAt)) return item.thoi_gian || "";
        const seconds = Math.max(0, Math.floor((Date.now() - createdAt) / 1000));
        if (seconds < 60) return "Vừa xong";
        const units = [
            [31536000, "năm"], [2592000, "tháng"], [86400, "ngày"],
            [3600, "giờ"], [60, "phút"]
        ];
        for (const unit of units) {
            if (seconds >= unit[0]) return Math.floor(seconds / unit[0]) + " " + unit[1] + " trước";
        }
        return item.thoi_gian || "";
    }

    function state(message) {
        body.replaceChildren();
        const node = document.createElement("div");
        node.className = "ndt-notification-popover__state";
        node.textContent = message;
        body.appendChild(node);
    }

    function makeItem(item) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "ndt-notification-item" + (item.da_doc ? "" : " is-unread");
        button.setAttribute("aria-label", item.tieu_de);

        const icon = document.createElement("span");
        icon.className = "ndt-notification-item__icon";
        icon.setAttribute("aria-hidden", "true");
        icon.textContent = typeMark(item);

        const copy = document.createElement("span");
        copy.className = "ndt-notification-item__copy";
        const title = document.createElement("strong");
        title.className = "ndt-notification-item__title";
        title.textContent = item.tieu_de;
        const content = document.createElement("span");
        content.className = "ndt-notification-item__body";
        content.textContent = item.noi_dung;
        const meta = document.createElement("small");
        meta.className = "ndt-notification-item__meta";
        meta.textContent = (item.loai_hien_thi || "Hệ thống") + " · " + relativeTime(item);
        copy.append(title, content, meta);

        const dot = document.createElement("span");
        dot.className = "ndt-notification-item__dot";
        dot.setAttribute("aria-hidden", "true");
        button.append(icon, copy, dot);

        button.addEventListener("click", function () { openNotice(item, button); });
        return button;
    }

    function group(title, groupItems, showAll) {
        if (!groupItems.length) return;
        const heading = document.createElement("div");
        heading.className = "ndt-notification-popover__group-title";
        const label = document.createElement("span");
        label.textContent = title;
        heading.appendChild(label);
        if (showAll) {
            const link = document.createElement("a");
            link.className = "ndt-notification-popover__all";
            link.href = inboxUrl;
            link.textContent = "Xem tất cả";
            heading.appendChild(link);
        }
        body.appendChild(heading);
        groupItems.forEach(function (item) { body.appendChild(makeItem(item)); });
    }

    function render() {
        const visible = activeTab === "unread" ? items.filter(function (item) { return !item.da_doc; }) : items;
        body.replaceChildren();
        if (!visible.length) {
            state(activeTab === "unread" ? "Bạn đã đọc tất cả thông báo." : "Chưa có thông báo nào.");
            return;
        }
        if (activeTab === "unread") {
            group("Mới", visible, true);
            return;
        }
        const unread = visible.filter(function (item) { return !item.da_doc; });
        const read = visible.filter(function (item) { return item.da_doc; });
        group("Mới", unread, unread.length > 0);
        group("Trước đó", read, unread.length === 0);
    }

    function load() {
        state("Đang tải thông báo…");
        return fetch(pollUrl, { headers: { Accept: "application/json" }, credentials: "same-origin" })
            .then(function (response) {
                if (!response.ok) throw new Error("load failed");
                return response.json();
            })
            .then(function (data) {
                items = Array.isArray(data.items) ? data.items : [];
                updateBadges(Number(data.so_chua_doc) || 0);
                render();
            })
            .catch(function () { state("Không thể tải thông báo. Vui lòng thử lại."); });
    }

    function openNotice(item, button) {
        button.disabled = true;
        fetch(item.open_url, {
            method: "POST",
            credentials: "same-origin",
            redirect: "follow",
            headers: { "X-CSRFToken": csrfToken(), "X-Requested-With": "XMLHttpRequest" }
        }).then(function (response) {
            if (!response.ok) throw new Error("open failed");
            item.da_doc = true;
            window.location.assign(response.url || item.detail_url);
        }).catch(function () {
            button.disabled = false;
            window.location.assign(item.detail_url);
        });
    }

    function open(trigger) {
        lastTrigger = trigger;
        panel.hidden = false;
        requestAnimationFrame(function () { panel.classList.add("is-open"); });
        document.body.classList.add("ndt-notification-open");
        triggers.forEach(function (item) { item.setAttribute("aria-expanded", "true"); });
        load().then(function () {
            if (panel.classList.contains("is-open")) closeButton.focus();
        });
    }

    function close() {
        panel.classList.remove("is-open");
        document.body.classList.remove("ndt-notification-open");
        triggers.forEach(function (item) { item.setAttribute("aria-expanded", "false"); });
        window.setTimeout(function () { panel.hidden = true; }, 180);
        if (lastTrigger && lastTrigger.isConnected) lastTrigger.focus();
    }

    triggers.forEach(function (trigger) {
        trigger.title = "Thông báo";
        trigger.setAttribute("aria-label", "Mở thông báo");
        trigger.setAttribute("aria-haspopup", "dialog");
        trigger.setAttribute("aria-expanded", "false");
        trigger.addEventListener("click", function (event) {
            if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
            event.preventDefault();
            if (panel.classList.contains("is-open")) close();
            else open(trigger);
        });
    });

    panel.querySelectorAll("[data-notice-tab]").forEach(function (tab) {
        tab.addEventListener("click", function () {
            activeTab = tab.dataset.noticeTab;
            panel.querySelectorAll("[data-notice-tab]").forEach(function (item) {
                const selected = item === tab;
                item.classList.toggle("is-active", selected);
                item.setAttribute("aria-selected", String(selected));
            });
            render();
        });
    });

    closeButton.addEventListener("click", close);
    document.querySelectorAll("[data-notification-open-url]").forEach(function (item) {
        item.addEventListener("click", function (event) {
            if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
            event.preventDefault();
            const openUrl = item.dataset.notificationOpenUrl;
            const fallbackUrl = item.dataset.notificationFallbackUrl || inboxUrl;
            item.setAttribute("aria-disabled", "true");
            fetch(openUrl, {
                method: "POST",
                credentials: "same-origin",
                redirect: "follow",
                headers: { "X-CSRFToken": csrfToken(), "X-Requested-With": "XMLHttpRequest" }
            }).then(function (response) {
                if (!response.ok) throw new Error("open failed");
                window.location.assign(response.url || fallbackUrl);
            }).catch(function () {
                item.removeAttribute("aria-disabled");
                window.location.assign(fallbackUrl);
            });
        });
    });
    document.addEventListener("keydown", function (event) {
        if (!panel.classList.contains("is-open")) return;
        if (event.key === "Escape") {
            close();
            return;
        }
        if (event.key !== "Tab") return;
        const focusable = Array.from(panel.querySelectorAll("a[href], button:not([disabled])"));
        if (!focusable.length) return;
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        if (event.shiftKey && document.activeElement === first) {
            event.preventDefault();
            last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
            event.preventDefault();
            first.focus();
        }
    });
    document.addEventListener("click", function (event) {
        if (!panel.classList.contains("is-open")) return;
        if (panel.contains(event.target) || triggers.some(function (trigger) { return trigger.contains(event.target); })) return;
        close();
    });
})();

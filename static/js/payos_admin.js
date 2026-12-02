(() => {
    const dialog = document.getElementById("payos-event-dialog");
    if (typeof dialog?.showModal !== "function") return;
    const content = dialog.querySelector("[data-payos-event-content]");
    let pending;
    for (const link of document.querySelectorAll("[data-payos-event-link]")) {
        link.setAttribute("aria-haspopup", "dialog");
        link.addEventListener("click", async (event) => {
            if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
            event.preventDefault();
            if (dialog.open) return;
            content.textContent = "Đang tải giao dịch…";
            dialog.showModal();
            const request = new AbortController();
            pending = request;
            try {
                const response = await fetch(link.href, { credentials: "same-origin", signal: request.signal });
                if (!response.ok || response.redirected) throw new Error("Detail unavailable");
                const page = new DOMParser().parseFromString(await response.text(), "text/html");
                const detail = page.getElementById("payos-event-detail");
                if (!detail) throw new Error("Detail unavailable");
                if (!request.signal.aborted) content.replaceChildren(detail);
            } catch {
                if (request.signal.aborted) return;
                const fallback = document.createElement("a");
                fallback.href = link.href;
                fallback.textContent = "Mở trang chi tiết";
                content.replaceChildren(fallback);
            }
        });
    }
    dialog.addEventListener("close", () => { pending?.abort(); content.replaceChildren(); });
})();

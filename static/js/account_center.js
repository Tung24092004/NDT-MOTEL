(() => {
    const documents = document.getElementById("giay-to");
    if (!documents) return;

    const revealDocuments = () => {
        if (window.location.hash === "#giay-to") documents.open = true;
    };
    window.addEventListener("hashchange", revealDocuments);
    document.querySelector('a[href="#giay-to"]')?.addEventListener("click", () => {
        documents.open = true;
    });
    revealDocuments();

    const dialog = document.getElementById("account-settings");
    if (typeof dialog?.showModal !== "function") return;
    const content = dialog.querySelector("[data-account-content]");
    const scrollArea = dialog.querySelector(".account-dialog__scroll");
    const status = dialog.querySelector(".account-dialog__status");
    const fallback = dialog.querySelector(".account-dialog__fallback");
    const close = dialog.querySelector("[data-account-close]");
    const panels = {
        profile: ["Hồ sơ cá nhân", "Cập nhật thông tin liên hệ và lưu trú của bạn."],
        security: ["Bảo mật", "Đổi mật khẩu đăng nhập tài khoản."],
    };
    let loading;
    let submitting = false;

    function setStatus(message, showFallback = false) {
        status.textContent = message;
        status.hidden = !message;
        fallback.hidden = !showFallback;
    }

    async function renderForm(response, panel, url, focusError = false) {
        if (!response.ok || response.redirected) throw new Error("Form unavailable");
        const page = new DOMParser().parseFromString(await response.text(), "text/html");
        const fragment = page.querySelector(`[data-account-panel-fragment="${panel}"]`);
        const form = fragment?.querySelector("form[data-p6i-form]");
        if (!form || !dialog.open) return false;
        fragment.querySelector(".security-form-panel__header")?.remove();
        form.action = url;
        form.querySelector(".profile-action-button--secondary, .security-action-button--secondary")
            ?.addEventListener("click", (event) => {
                event.preventDefault();
                if (!submitting) dialog.close();
            });
        form.addEventListener("submit", (event) => saveForm(event, panel));
        window.ndtAuthFoundation?.bindPasswordToggles(form);
        content.replaceChildren(fragment);
        setStatus("");
        scrollArea.scrollTop = 0;
        if (focusError) {
            fragment.querySelector('[aria-invalid="true"], [data-p6i-error-summary]')?.focus();
        }
        return true;
    }

    async function saveForm(event, panel) {
        event.preventDefault();
        if (submitting) return;
        const form = event.currentTarget;
        const button = event.submitter || form.querySelector('button[type="submit"]');
        submitting = true;
        if (button) button.disabled = true;
        form.setAttribute("aria-busy", "true");
        setStatus("");
        try {
            const response = await fetch(form.action, {
                method: "POST",
                mode: "same-origin",
                headers: { "X-Account-Panel": panel },
                body: new FormData(form),
            });
            if (response.ok && response.headers.get("Content-Type")?.includes("application/json")) {
                const result = await response.json();
                if (result.saved) {
                    window.location.reload();
                    return;
                }
            }
            if (!await renderForm(response, panel, form.action, true)) throw new Error("Form unavailable");
        } catch {
            setStatus("Không thể lưu lúc này. Vui lòng thử lại.", true);
        } finally {
            submitting = false;
            if (button) button.disabled = false;
            form.removeAttribute("aria-busy");
        }
    }

    for (const link of document.querySelectorAll("[data-account-panel]")) {
        const panel = link.dataset.accountPanel;
        if (!Object.hasOwn(panels, panel)) continue;
        link.setAttribute("aria-haspopup", "dialog");
        link.addEventListener("click", async (event) => {
            if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
            event.preventDefault();
            if (dialog.open) return;
            dialog.dataset.panel = panel;
            const [title, description] = panels[panel];
            dialog.querySelector("h2").textContent = title;
            dialog.querySelector("[data-account-description]").textContent = description;
            fallback.href = link.href;
            setStatus("Đang tải…");
            dialog.showModal();
            const request = new AbortController();
            loading = request;
            try {
                const response = await fetch(link.href, { mode: "same-origin", signal: request.signal });
                if (request.signal.aborted) return;
                if (!await renderForm(response, panel, link.href)) throw new Error("Form unavailable");
            } catch {
                if (!request.signal.aborted) setStatus("Không thể tải biểu mẫu.", true);
            }
        });
    }

    close.addEventListener("click", () => { if (!submitting) dialog.close(); });
    dialog.addEventListener("cancel", (event) => { if (submitting) event.preventDefault(); });
    dialog.addEventListener("click", (event) => {
        if (event.target === dialog && !submitting) dialog.close();
    });
    dialog.addEventListener("close", () => {
        loading?.abort();
        content.replaceChildren();
    });
})();

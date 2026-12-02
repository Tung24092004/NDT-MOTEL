(() => {
    const dialog = document.getElementById("policy-dialog");
    const details = document.querySelector(".policy-details");
    if (!details || typeof dialog?.showModal !== "function") return;

    const content = dialog.querySelector(".policy-dialog__content");
    const cards = new Map();
    let trigger;

    function openOffer(card, detail) {
        const article = detail.cloneNode(true);
        article.removeAttribute("id");
        article.querySelector("h3").id = "policy-dialog-title";
        content.replaceChildren(article);
        trigger = card;
        if (!dialog.open) dialog.showModal();
        content.scrollTop = 0;
    }

    for (const card of document.querySelectorAll(".policy-offer-card")) {
        const detail = document.getElementById(card.hash.slice(1));
        if (!detail || !details.contains(detail)) continue;
        cards.set(card.hash, { card, detail });
    }

    if (cards.size !== details.querySelectorAll(".policy-detail").length) return;

    for (const { card, detail } of cards.values()) {
        card.setAttribute("aria-haspopup", "dialog");
        card.setAttribute("aria-controls", dialog.id);
        card.addEventListener("click", (event) => {
            if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
            event.preventDefault();
            openOffer(card, detail);
        });
    }
    details.hidden = true;

    function openLinkedOffer() {
        const offer = cards.get(window.location.hash);
        if (offer) openOffer(offer.card, offer.detail);
    }

    dialog.addEventListener("click", (event) => {
        if (event.target === dialog) dialog.close();
    });
    dialog.addEventListener("close", () => {
        if (dialog.open) return;
        content.replaceChildren();
        trigger?.focus({ preventScroll: true });
    });
    window.addEventListener("hashchange", openLinkedOffer);
    openLinkedOffer();
})();

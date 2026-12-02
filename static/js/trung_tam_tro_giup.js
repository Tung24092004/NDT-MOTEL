(() => {
    const search = document.getElementById("helpSearch");
    if (!search) return;

    const clear = document.getElementById("helpClearSearch");
    const status = document.getElementById("helpSearchStatus");
    const empty = document.getElementById("helpEmpty");
    const dialog = document.getElementById("helpDialog");
    const content = dialog.querySelector(".help-dialog__content");
    const wordsIn = (text) => text.toLowerCase().normalize("NFD")
        .replace(/[\u0300-\u036f]/g, "").replace(/đ/g, "d").match(/[a-z0-9]+/g) || [];

    const topics = [...document.querySelectorAll(".help-topic")].map((card) => {
        const guide = document.getElementById(card.hash.slice(1));
        const terms = wordsIn(`${card.textContent} ${card.dataset.helpSearch} ${guide.textContent}`);
        return { card, guide, terms };
    });

    function updateSearch() {
        const words = wordsIn(search.value);
        let count = 0;
        for (const { card, terms } of topics) {
            const matches = words.length === 1
                ? terms.some((term) => term.startsWith(words[0]))
                : words.every((word) => terms.includes(word));
            card.hidden = !matches;
            if (!card.hidden) count += 1;
        }
        clear.hidden = search.value.length === 0;
        empty.hidden = count > 0;
        status.textContent = words.length ? `${count} chủ đề phù hợp` : "";
    }

    search.closest(".help-search").hidden = false;
    search.addEventListener("input", updateSearch);
    clear.addEventListener("click", () => {
        search.value = "";
        updateSearch();
        search.focus();
    });
    updateSearch();

    if (typeof dialog.showModal !== "function") return;
    document.querySelector(".help-articles").hidden = true;
    let trigger;

    function openTopic({ card, guide }) {
        const article = guide.cloneNode(true);
        article.removeAttribute("id");
        article.querySelector("h2").id = "helpDialogTitle";
        content.replaceChildren(article);
        trigger = card;
        if (!dialog.open) dialog.showModal();
        content.scrollTop = 0;
    }

    for (const topic of topics) {
        topic.card.setAttribute("aria-haspopup", "dialog");
        topic.card.setAttribute("aria-controls", dialog.id);
        topic.card.addEventListener("click", (event) => {
            if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
            event.preventDefault();
            openTopic(topic);
        });
    }

    function openLinkedTopic() {
        const topic = topics.find(({ card }) => card.hash === window.location.hash);
        if (topic) {
            search.value = "";
            updateSearch();
            openTopic(topic);
        }
    }

    dialog.addEventListener("click", (event) => {
        if (event.target === dialog) dialog.close();
    });
    dialog.addEventListener("close", () => {
        if (dialog.open) return;
        content.replaceChildren();
        trigger?.focus({ preventScroll: true });
    });
    window.addEventListener("hashchange", openLinkedTopic);
    openLinkedTopic();
})();

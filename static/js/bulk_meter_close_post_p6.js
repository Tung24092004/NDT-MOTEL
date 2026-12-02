(() => {
  "use strict";

  const form = document.querySelector("[data-bulk-monthly-form]");
  if (!form) return;

  const all = form.querySelector("[data-select-all]");
  const boxes = [...form.querySelectorAll("[data-row-check]")];
  const rows = [...form.querySelectorAll("[data-contract-row]")];
  const count = form.querySelector("[data-selected-count]");
  const total = form.querySelector("[data-selected-total]");
  const submit = form.querySelector("[data-submit-bulk]");
  const pagination = form.querySelector(".bulk-meter-pagination");
  const previousPage = form.querySelector("[data-page-prev]");
  const nextPage = form.querySelector("[data-page-next]");
  const pageLabel = form.querySelector("[data-page-label]");
  const pageSize = 12;
  let page = 0;

  const formatVnd = (value) => new Intl.NumberFormat("vi-VN", {
    maximumFractionDigits: 3,
  }).format(value);

  const sync = () => {
    const selected = boxes.filter((box) => box.checked);
    count.textContent = selected.length;
    const selectedTotal = selected.reduce((sum, box) => (
      sum + Number(box.closest("[data-contract-row]").dataset.estimatedTotal || 0)
    ), 0);
    total.textContent = formatVnd(selectedTotal / 1000);
    submit.disabled = !selected.length;
    submit.textContent = selected.length ? `Tạo ${selected.length} bản nháp` : "Tạo bản nháp";
    if (all) {
      all.checked = selected.length === boxes.length && boxes.length > 0;
      all.indeterminate = selected.length > 0 && selected.length < boxes.length;
    }
  };

  const renderPage = () => {
    const pageCount = Math.max(1, Math.ceil(rows.length / pageSize));
    page = Math.min(page, pageCount - 1);
    rows.forEach((row, index) => {
      const visible = Math.floor(index / pageSize) === page;
      row.hidden = !visible;
      const detail = form.querySelector(`[data-contract-detail="${row.querySelector("[data-detail-toggle]").dataset.detailToggle}"]`);
      if (!visible && detail) {
        detail.hidden = true;
        const trigger = row.querySelector("[data-detail-toggle]");
        trigger.textContent = "Xem chi tiết";
        trigger.setAttribute("aria-expanded", "false");
      }
    });
    if (pagination) {
      pagination.hidden = rows.length <= pageSize;
      pageLabel.textContent = `Trang ${page + 1}/${pageCount}`;
      previousPage.disabled = page === 0;
      nextPage.disabled = page === pageCount - 1;
    }
  };

  form.addEventListener("change", (event) => {
    if (event.target === all) boxes.forEach((box) => { box.checked = all.checked; });
    sync();
  });

  form.addEventListener("click", (event) => {
    const trigger = event.target.closest("[data-detail-toggle]");
    if (!trigger) return;
    const detail = form.querySelector(`[data-contract-detail="${trigger.dataset.detailToggle}"]`);
    const willOpen = detail.hidden;
    form.querySelectorAll("[data-contract-detail]").forEach((item) => { item.hidden = true; });
    form.querySelectorAll("[data-detail-toggle]").forEach((item) => {
      item.textContent = "Xem chi tiết";
      item.setAttribute("aria-expanded", "false");
    });
    detail.hidden = !willOpen;
    if (willOpen) {
      trigger.textContent = "Thu gọn";
      trigger.setAttribute("aria-expanded", "true");
    }
  });

  previousPage?.addEventListener("click", () => { page -= 1; renderPage(); });
  nextPage?.addEventListener("click", () => { page += 1; renderPage(); });
  form.addEventListener("submit", () => { submit.disabled = true; });
  sync();
  renderPage();
})();

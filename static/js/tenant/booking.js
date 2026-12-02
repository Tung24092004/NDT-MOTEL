
(() => {
  'use strict';

  // Chức năng dùng chung trên trang đặt phòng.
  const qr = document.querySelector('#deposit-qr-image');

  if (qr) {
    qr.addEventListener('error', () => {
      const error = document.querySelector('#qr-error');
      if (error) error.hidden = false;
    });
  }

  document.querySelectorAll('[data-copy-target]').forEach(button => {
    button.addEventListener('click', async () => {
      const value = document.getElementById(
        button.dataset.copyTarget
      )?.textContent.trim() || '';

      const feedback = button.parentElement.querySelector('.copy-feedback');

      try {
        await navigator.clipboard.writeText(value);
        if (feedback) feedback.textContent = 'Đã sao chép';
      } catch (error) {
        if (feedback) feedback.textContent = 'Không thể sao chép tự động';
      }
    });
  });

  document.querySelectorAll('[data-cancel-booking-form]').forEach(cancelForm => {
    function rememberCancelTrigger(event) {
      const trigger = event.target.closest(
        'button[type=submit], input[type=submit]'
      );

      if (trigger && cancelForm.contains(trigger)) {
        cancelForm.ndtDialogTrigger = trigger;
      }
    }

    cancelForm.addEventListener('focusin', rememberCancelTrigger);
    cancelForm.addEventListener('pointerdown', rememberCancelTrigger);
    cancelForm.addEventListener('click', rememberCancelTrigger);

    cancelForm.addEventListener('submit', async event => {
      if (cancelForm.dataset.confirmed === 'true') return;

      event.preventDefault();

      const confirmation = window.NDTFoundationDialog.confirm({
        title: cancelForm.dataset.confirmTitle,
        message: cancelForm.dataset.confirmMessage,
        confirmLabel: 'Xác nhận hủy',
        danger: true,
        trigger: cancelForm.ndtDialogTrigger ||
          event.submitter ||
          document.activeElement
      });

      document.querySelector(
        '.ndt-f5-dialog__actions [data-ndt-f5-dialog-cancel]'
      )?.focus();

      const confirmed = await confirmation;

      if (confirmed) {
        cancelForm.dataset.confirmed = 'true';

        cancelForm.requestSubmit(
          cancelForm.ndtDialogTrigger ||
          event.submitter ||
          undefined
        );
      }
    });
  });

  document.querySelectorAll('[data-cancel-collapse]').forEach(button => {
    button.addEventListener('click', () => {
      const details = button.closest('details');
      if (details) details.open = false;
    });
  });

  // Quy trình đặt phòng 6 bước.
  const form = document.querySelector('#booking-create');
  if (!form) return;

  const sections = [...form.querySelectorAll('[data-step]')];
  const rows = document.querySelector('#companion-rows');
  const workspace = form.querySelector('.booking-workspace');
  const total = document.querySelector('#id_companions-TOTAL_FORMS');
  const people = form.querySelector('[name=so_nguoi_o]');
  const capacity = Number(form.dataset.capacity);
  people.readOnly = true;
  const add = document.querySelector('#add-companion');
  const companionActions = document.querySelector('#companion-actions');
  const companionEmpty = document.querySelector('#companion-empty');
  const progress = [...document.querySelectorAll('.booking-progress li')];
  const progressName = document.querySelector('#booking-current-step-name');
  const progressCount = document.querySelector('#booking-progress-count');
  const progressBar = document.querySelector('#booking-progress-bar');
  const actionTitle = document.querySelector('#booking-action-title');
  const wizard = true;

  const prepareCompanions = document.querySelector('#prepare-companions');

  if (prepareCompanions) {
    prepareCompanions.hidden = true;
  }

  // Ưu đãi sử dụng radio, không phải select.
  const discountRadios = [
    ...form.querySelectorAll('input[name="uu_dai"]')
  ];

  const studentProof = form.querySelector(
    '[name="minh_chung_sinh_vien"]'
  );

  const studentProofField = document.querySelector(
    '#booking-student-proof-field'
  );

  const discountStatus = document.querySelector(
    '#booking-discount-status'
  );

  if (!discountRadios.some(radio => radio.checked)) {
    const noDiscount = discountRadios.find(
      radio => radio.value === 'none'
    );
    if (noDiscount) noDiscount.checked = true;
  }

  let step = 0;
  let discountQuoteReady = false;
  let discountQuoteKey = '';
  let discountQuoteBusy = false;

  function setText(id, value) {
    const element = document.getElementById(id);
    if (element) element.textContent = value;
  }

  function selectedDiscount() {
    return form.querySelector(
      'input[name="uu_dai"]:checked'
    )?.value || '';
  }

  // Chỉ bật tải minh chứng khi chọn ưu đãi sinh viên.
  function updateStudentProof() {
    const isStudent = selectedDiscount() === 'sinh_vien';

    if (studentProofField) {
      studentProofField.hidden = !isStudent;
    }

    if (studentProof) {
      studentProof.required = isStudent;
      studentProof.disabled = !isStudent;
    }
  }

  function quoteKey() {
    const start = form.querySelector(
      '[name="ngay_nhan_phong"]'
    )?.value || '';

    const months = form.querySelector(
      '[name="so_thang_thue"]'
    )?.value || '';

    const discount = selectedDiscount();
    const file = studentProof?.files?.[0];

    return JSON.stringify([
      start,
      months,
      discount,
      discount === 'sinh_vien'
        ? [
            file?.name || '',
            file?.size || 0,
            file?.lastModified || 0
          ]
        : []
    ]);
  }

  function clearDiscountQuote() {
    discountQuoteReady = false;
    discountQuoteKey = '';

    setText('booking-cost-months', 'Chờ báo giá');
    setText('booking-original-rent', 'Chờ báo giá');
    setText('booking-discount-name', 'Chưa xác nhận');
    setText('booking-discount-total', 'Chưa có báo giá');
    setText('booking-final-rent', 'Chưa có báo giá');

    setText('confirmation-discount-name', 'Chưa xác nhận');
    setText('confirmation-discount-total', 'Chưa có báo giá');
    setText('confirmation-final-rent', 'Chưa có báo giá');

    if (discountStatus) {
      discountStatus.textContent =
        'Tiếp tục để kiểm tra và cập nhật ưu đãi.';
    }
  }

  function copyQuoteToPage(page) {
    const ids = [
      'booking-cost-months',
      'booking-original-rent',
      'booking-discount-name',
      'booking-discount-total',
      'booking-final-rent',
      'confirmation-discount-name',
      'confirmation-discount-total',
      'confirmation-final-rent'
    ];

    ids.forEach(id => {
      const source = page.getElementById(id);
      const target = document.getElementById(id);

      if (source && target) {
        target.textContent = source.textContent.trim();
      }
    });

    const status = page.getElementById('booking-discount-status');

    if (discountStatus) {
      discountStatus.textContent =
        status?.textContent.trim() ||
        'Đã cập nhật chi phí theo ưu đãi được chọn.';
    }
  }

  async function refreshDiscountQuote() {
    if (discountQuoteBusy) return false;

    updateStudentProof();

    const currentKey = quoteKey();

    if (discountQuoteReady && discountQuoteKey === currentKey) {
      return true;
    }

    const start = form.querySelector(
      '[name="ngay_nhan_phong"]'
    );

    const months = form.querySelector(
      '[name="so_thang_thue"]'
    );

    if (!start?.value || !months?.value) {
      if (discountStatus) {
        discountStatus.textContent =
          'Vui lòng chọn ngày nhận phòng và thời hạn thuê.';
      }
      return false;
    }

    if (!start.checkValidity()) {
      start.reportValidity();
      return false;
    }

    if (!months.checkValidity()) {
      months.reportValidity();
      return false;
    }

    if (
      selectedDiscount() === 'sinh_vien' &&
      !studentProof?.files?.length
    ) {
      if (discountStatus) {
        discountStatus.textContent =
          'Vui lòng tải minh chứng sinh viên.';
      }

      studentProof?.reportValidity();
      return false;
    }

    discountQuoteBusy = true;

    const nextButton = document.querySelector('#booking-next');

    if (nextButton) {
      nextButton.disabled = true;
      nextButton.setAttribute('aria-busy', 'true');
    }

    if (discountStatus) {
      discountStatus.textContent =
        'Đang kiểm tra ưu đãi và tính tiền thuê...';
    }

    try {
      const data = new FormData(form);
      data.set('uu_dai', selectedDiscount());

      // Chỉ xem báo giá, chưa tạo yêu cầu đặt phòng.
      data.set('action', 'preview_quote');

      const response = await fetch(
        form.getAttribute('action') || window.location.href,
        {
          method: 'POST',
          body: data,
          credentials: 'same-origin',
          headers: {
            'X-Requested-With': 'XMLHttpRequest'
          }
        }
      );

      if (!response.ok) {
        throw new Error(
          'Không thể lấy báo giá. Vui lòng thử lại.'
        );
      }

      const html = await response.text();
      const page = new DOMParser().parseFromString(
        html,
        'text/html'
      );

      const quoteError = page.querySelector('.rental-error');
      const formError = page.querySelector(
        '.booking-alert:not(.rental-error)'
      );

      const quoteReady = page.querySelector(
        '#booking-final-rent[data-quote-ready="true"]'
      );

      if (quoteError || (!quoteReady && formError)) {
        const errorText = (
          quoteError || formError
        ).textContent.trim();

        throw new Error(
          errorText || 'Ưu đãi không hợp lệ.'
        );
      }

      const finalRent = page.getElementById(
        'booking-final-rent'
      );

      if (
        !finalRent || finalRent.dataset.quoteReady !== 'true'
      ) {
        throw new Error(
          'Chưa thể tính báo giá. Vui lòng kiểm tra thông tin thuê.'
        );
      }

      // Không sử dụng kết quả cũ nếu người dùng đã đổi ưu đãi.
      if (currentKey !== quoteKey()) {
        throw new Error(
          'Thông tin ưu đãi đã thay đổi. Vui lòng bấm Tiếp tục lại.'
        );
      }

      // Tiền giảm lấy từ báo giá máy chủ.
      copyQuoteToPage(page);

      discountQuoteKey = currentKey;
      discountQuoteReady = true;

      return true;
    } catch (error) {
      clearDiscountQuote();

      if (discountStatus) {
        discountStatus.textContent =
          error.message ||
          'Không thể kiểm tra ưu đãi. Vui lòng thử lại.';
      }

      return false;
    } finally {
      discountQuoteBusy = false;

      if (nextButton) {
        nextButton.disabled = false;
        nextButton.removeAttribute('aria-busy');
      }
    }
  }

  function restoreCompanionRows() {
    rows.querySelectorAll('.companion-row').forEach(row => {
      const deleted = row.querySelector('[name$="-DELETE"]');
      if (deleted && deleted.checked) {
        row.hidden = true;
        row.querySelectorAll('input, select, textarea').forEach(field => {
          if (!field.name.endsWith('-DELETE')) {
            field.disabled = true;
          }
        });
      }
    });
  }

  function updateSummary() {
    const active = [
      ...rows.querySelectorAll('.companion-row')
    ].filter(row =>
      !row.hidden &&
      !row.querySelector('[name$="-DELETE"]')?.checked
    );

    active.forEach((row, index) => {
      row.querySelectorAll(
        '[name$="-ho_ten"], [name$="-cccd"]'
      ).forEach(field => {
        field.required = true;
      });
      const number = row.querySelector('.companion-number');

      if (number) {
        number.textContent = index + 1;
      }
    });

    const chosen = active.length + 1;
    people.value = chosen;
    const requiredCompanions = Math.max(0, chosen - 1);

    setText(
      'remaining-preview',
      `${Math.max(0, capacity - chosen)} chỗ`
    );

    setText('people-preview', `${chosen} người`);
    setText('companion-total', `${chosen} người`);

    setText(
      'companion-required',
      `${requiredCompanions} người`
    );

    setText(
      'companion-count',
      requiredCompanions
        ? `Đã khai ${active.length} / ${requiredCompanions} người đi cùng`
        : 'Không cần khai người đi cùng.'
    );

    companionEmpty.hidden = active.length !== 0;

    companionActions.hidden = false;

    add.disabled =
      active.length + 1 >= capacity ||
      Number(total.value) >= 100;

    const start = form.querySelector(
      '[name="ngay_nhan_phong"]'
    ).value;

    const months = Number(
      form.querySelector('[name="so_thang_thue"]').value
    );

    let startText = 'Chưa chọn ngày';

    if (start) {
      const [year, month, day] = start.split('-').map(Number);

      startText = new Date(
        Date.UTC(year, month - 1, day)
      ).toLocaleDateString('vi-VN', {
        timeZone: 'UTC'
      });
    }

    setText('start-preview', startText);

    setText(
      'months-preview',
      months >= 1 && months <= 36
        ? `${months} tháng`
        : 'Chưa chọn'
    );

    let endText = 'Chưa chọn ngày';

    if (start && months >= 1 && months <= 36) {
      const [year, month, day] = start.split('-').map(Number);

      const target = new Date(
        Date.UTC(year, month - 1 + months, 1)
      );

      const last = new Date(
        Date.UTC(
          target.getUTCFullYear(),
          target.getUTCMonth() + 1,
          0
        )
      ).getUTCDate();

      target.setUTCDate(Math.min(day, last));

      if (day <= last) {
        target.setUTCDate(target.getUTCDate() - 1);
      }

      endText = target.toLocaleDateString('vi-VN', {
        timeZone: 'UTC'
      });
    }

    setText('checkout-preview', endText);
    setText('confirmation-checkin', startText);
    setText('confirmation-checkout', endText);

    setText(
      'confirmation-months',
      months >= 1 && months <= 36
        ? `${months} tháng`
        : 'Chưa chọn'
    );

    setText('confirmation-people', `${chosen} người`);

    setText(
      'confirmation-companions',
      requiredCompanions
        ? active.length === requiredCompanions
          ? `Đã khai đủ ${active.length} / ${requiredCompanions} người đi cùng`
          : `Chưa khai đủ: ${active.length} / ${requiredCompanions} người đi cùng`
        : 'Không cần khai người đi cùng.'
    );

    const consent = form.querySelector(
      '[name="da_dong_y_dieu_khoan"]'
    ).checked;

    setText(
      'confirmation-consent',
      consent ? 'Đã đồng ý' : 'Chưa đồng ý'
    );

    const summary = document.querySelector(
      '#confirmation-summary'
    );

    summary.replaceChildren();

    const sharing = form.querySelector(
      '[name="dong_y_nhan_yeu_cau_ghep"]'
    ).checked ? 'Có' : 'Không';

    const values = [
      `Nhận phòng: ${start || 'Chưa chọn'}; trả dự kiến: ${endText}; ${months} tháng`,
      `${chosen} người; nhận yêu cầu ghép sau này: ${sharing}`,
      ...active.map(row => {
        const name = row.querySelector(
          '[name$="-ho_ten"]'
        )?.value || '';

        const cccd = row.querySelector(
          '[name$="-cccd"]'
        )?.value || '';

        return `${name} · ${cccd}`;
      }),
      `Điều khoản: ${consent ? 'Đã đồng ý' : 'Chưa đồng ý'}`
    ];

    values.forEach(value => {
      const paragraph = document.createElement('p');
      paragraph.textContent = value;
      summary.append(paragraph);
    });
  }

  function showStep(index) {
    step = index;

    workspace.classList.toggle('is-step-one', step === 0);
    workspace.classList.toggle('is-step-two', step === 1);
    workspace.classList.toggle('is-step-three', step === 2);
    workspace.classList.toggle('is-step-four', step === 3);
    workspace.classList.toggle('is-step-five', step === 4);
    workspace.classList.toggle('is-step-six', step === 5);

    if (wizard) {
      sections.forEach((section, sectionIndex) => {
        section.hidden = sectionIndex !== step;
      });
    }

    progress.forEach((item, index) => {
      item.classList.toggle('is-complete', index < step);

      if (index === step) {
        item.setAttribute('aria-current', 'step');
      } else {
        item.removeAttribute('aria-current');
      }

      const canReturn = index < step;
      item.classList.toggle('is-returnable', canReturn);
      item.tabIndex = canReturn ? 0 : -1;
      item.setAttribute(
        'aria-label',
        canReturn
          ? `Quay lại bước ${index + 1}: ${item.dataset.stepName}`
          : `Bước ${index + 1}: ${item.dataset.stepName}`
      );
    });

    const currentName = progress[step]?.dataset.stepName || '';

    if (progressName) progressName.textContent = currentName;
    if (progressCount) {
      progressCount.textContent = `Bước ${step + 1} / ${sections.length}`;
    }
    if (progressBar) {
      progressBar.style.width = `${((step + 1) / sections.length) * 100}%`;
    }
    if (actionTitle) {
      actionTitle.textContent = step === sections.length - 1
        ? 'Sẵn sàng gửi yêu cầu'
        : currentName;
    }

    const previous = document.querySelector('#booking-prev');

    previous.hidden = step === 0;
    previous.disabled = step === 0;

    const isFinalStep = step === sections.length - 1;

    document.querySelector('#booking-next').hidden = isFinalStep;
    document.querySelector('#booking-submit').hidden = !isFinalStep;

    const position = document.querySelector('#step-position');

    position.hidden = false;
    position.replaceChildren();

    const current = document.createElement('strong');
    current.textContent = `Bước ${step + 1}`;

    const totalText = document.createElement('span');
    totalText.textContent = `trong ${sections.length}`;

    position.append(current, totalText);

    updateSummary();
  }

  function validate(section) {
    const invalid = [
      ...section.querySelectorAll('input, select, textarea')
    ].find(element => {
      return !element.disabled && !element.checkValidity();
    });

    if (invalid) {
      invalid.reportValidity();
      return false;
    }

    return true;
  }

  add.addEventListener('click', () => {
    const index = Number(total.value);

    if (add.disabled) return;

    const template = document.querySelector(
      '#companion-template'
    );

    rows.insertAdjacentHTML(
      'beforeend',
      template.innerHTML.replaceAll('__prefix__', index)
    );

    total.value = index + 1;
    updateSummary();
  });

  rows.addEventListener('click', event => {
    const button = event.target.closest(
      '.remove-companion'
    );

    if (!button) return;

    const row = button.closest('.companion-row');

    row.querySelector(
      '[name$="-DELETE"]'
    ).checked = true;

    row.hidden = true;

    row.querySelectorAll(
      'input, select, textarea'
    ).forEach(element => {
      if (!element.name.endsWith('-DELETE')) {
        element.disabled = true;
      }
    });

    updateSummary();
  });

  form.addEventListener('input', updateSummary);

  // Theo dõi cả 4 radio, không chỉ radio đầu tiên.
  const quoteFields = [
    ...[
      'ngay_nhan_phong',
      'so_thang_thue',
      'minh_chung_sinh_vien'
    ].map(name => {
      return form.querySelector(`[name="${name}"]`);
    }),
    ...discountRadios
  ].filter(Boolean);

  quoteFields.forEach(field => {
    field.addEventListener('input', () => {
      updateStudentProof();
      clearDiscountQuote();
    });

    field.addEventListener('change', () => {
      updateStudentProof();
      clearDiscountQuote();
    });
  });

  updateStudentProof();

  progress.forEach((item, index) => {
    const returnToStep = () => {
      if (index < step) showStep(index);
    };

    item.addEventListener('click', returnToStep);
    item.addEventListener('keydown', event => {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        returnToStep();
      }
    });
  });

  document.querySelector(
    '.booking-step-actions'
  ).hidden = !wizard;

  document.querySelector(
    '#booking-prev'
  ).addEventListener('click', () => {
    if (step > 0) {
      showStep(step - 1);
    }
  });

  document.querySelector(
    '#booking-next'
  ).addEventListener('click', async () => {
    if (!validate(sections[step])) return;

    // Bước 5: kiểm tra ưu đãi và báo giá trước bước 6.
    if (step === 4) {
      const validQuote = await refreshDiscountQuote();

      if (!validQuote) return;
    }

    if (step < sections.length - 1) {
      showStep(step + 1);
    }
  });

  // NDT STEP5 PREMIUM V4: reuse server preview, never submit booking.
  const previewQuoteButton = document.querySelector('#ndt-preview-quote');
  previewQuoteButton?.addEventListener('click', async () => {
    if (step !== 4 || discountQuoteBusy) return;
    previewQuoteButton.disabled = true;
    try { await refreshDiscountQuote(); }
    finally { previewQuoteButton.disabled = false; }
  });

  form.noValidate = true;

  form.addEventListener('submit', event => {
    updateSummary();
    const submitter = event.submitter;

    if (submitter?.value !== 'prepare_occupants') {
      if (
        !discountQuoteReady ||
        discountQuoteKey !== quoteKey()
      ) {
        event.preventDefault();
        showStep(4);

        if (discountStatus) {
          discountStatus.textContent =
            'Vui lòng kiểm tra lại ưu đãi và tiền thuê trước khi gửi yêu cầu.';
        }

        return;
      }
    }

    for (let index = 0; index < sections.length; index++) {
      const invalid = [
        ...sections[index].querySelectorAll(
          'input, select, textarea'
        )
      ].some(element => {
        return !element.disabled && !element.checkValidity();
      });

      if (invalid) {
        event.preventDefault();
        showStep(index);
        validate(sections[index]);
        return;
      }
    }

    if (
      submitter &&
      submitter.value !== 'prepare_occupants'
    ) {
      submitter.disabled = true;
      submitter.setAttribute('aria-busy', 'true');
    }
  });

  restoreCompanionRows();

  const errorStep = sections.findIndex(section =>
    section.querySelector('.errorlist')
  );

  showStep(
    form.dataset.hasErrors === 'true' && errorStep >= 0
      ? errorStep
      : 0
  );
})();

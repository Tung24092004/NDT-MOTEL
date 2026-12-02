/* Progressive enhancement for tenant pages. */
(() => {
    const root = document.querySelector('.tenant-ui');
    if (!root) return;

    root.querySelectorAll('table').forEach(table => {
        if (table.parentElement.classList.contains('tenant-table-scroll')) {
            return;
        }

        const wrap = document.createElement('div');
        wrap.className = 'tenant-table-scroll';
        wrap.tabIndex = 0;
        wrap.setAttribute('role', 'region');
        wrap.setAttribute(
            'aria-label',
            'Bảng dữ liệu, cuộn ngang để xem thêm'
        );

        table.before(wrap);
        wrap.append(table);
    });

    root.addEventListener('submit', event => {
        const form = event.target;

        if (
            form.method.toLowerCase() !== 'post' ||
            event.defaultPrevented
        ) {
            return;
        }

        if (form.dataset.submitting === 'true') {
            event.preventDefault();
            return;
        }

        form.dataset.submitting = 'true';
        form.setAttribute('aria-busy', 'true');

        setTimeout(() => {
            if (event.defaultPrevented) {
                delete form.dataset.submitting;
                form.removeAttribute('aria-busy');
            }
        }, 0);
    });

    window.addEventListener('pageshow', () => {
        root.querySelectorAll('form').forEach(form => {
            delete form.dataset.submitting;
            form.removeAttribute('aria-busy');
        });
    });
})();

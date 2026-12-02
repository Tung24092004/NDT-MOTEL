# Phase 4A - Public room list synchronization

## Root cause

Trang chu va `/phong/` deu doc toan bo `Phong`, nhung dung hai thu tu khac:

- Trang chu: `co_so__ten_co_so`, `so_phong`, sau do template cat 6 card.
- `/phong/`: `co_so__quan`, `co_so__ten_co_so`, `so_phong`, sau do phan trang 12 card.

Vi vay 6 phong o Trang chu co the khong phai la 6 phong dau cua `/phong/`.
Fallback anh cung khac: Trang chu hien khoi text, con `/phong/` hien placeholder SVG.

## Change

- `core/dich_vu/phong_cong_khai.py` la query contract read-only chung.
- Trang chu dung contract nay, gioi han UX 6 card trong view va hien ro `6 tren N`.
- `/phong/` dung cung contract truoc khi filter va pagination.
- Card Trang chu dung cung fallback anh SVG, giu gia VND/trang thai/dien tich/suc chua,
  them action dat phong chi khi gate backend cho phep.
- Guest nhan action dang nhap, tenant nhan link dat phong, Admin van thay card nhung
  khong duoc dua vao workflow tenant.

## Browser evidence

Baseline: `luu_tru/kiem_thu/phase4a_baseline/`

Final: `luu_tru/kiem_thu/phase4a_final/`

Moi thu muc co 12 anh: Trang chu va `/phong/`, desktop `1440x900` va mobile
`390x844`, cho guest, tenant va Admin. `results.json` ghi room order, image source,
booking action, HTTP status, broken image va overflow.

Fixture 13 phong xac nhan truoc sua Trang chu la `P4A-01,03,05,07,09,11`, con
`/phong/` bat dau `P4A-02,04,06,08,10,12`. Sau sua, Trang chu la dung 6 phong
dau cua `/phong/`: `P4A-02,04,06,08,10,12` cho ca ba vai tro.

## Verification

- `manage.py test core.tests.visual_phase4a_public_rooms --noinput -v 2`: 2/2 OK.
- `manage.py check`: OK.
- `manage.py makemigrations --check --dry-run`: No changes detected.
- `manage.py test core --noinput -v 2`: 329/329 OK.

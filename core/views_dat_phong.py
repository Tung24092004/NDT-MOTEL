
"""Tenant-only booking UI; all financial writers delegate to phase4 services."""

from functools import wraps
from core.views_payos import render_checkout

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction, IntegrityError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from .models import (
    DatPhong, NguoiThue, NhatKyThaoTac, Phong,
    ThongBao, YeuCauHuyDatPhong,
)
from .bieu_mau_dat_phong import BookingForm, CompanionFormSet, RentalQuoteForm
from .dich_vu import dat_phong as dich_vu_dat_phong, tien_coc
from .dich_vu import chung_tu_thanh_toan
from .dich_vu import xac_minh_chung_tu_ocr
from .dich_vu.dieu_kien_o_ghep import dieu_kien_o_ghep
from .dich_vu.phong_cong_khai import (
    gan_trang_thai_cong_khai,
    queryset_phong_cong_khai,
    them_giu_cho_cong_khai,
)
from .dich_vu.thong_bao_dat_phong import (
    notify_admins, notify_tenant_booking_event,
)
from .dich_vu.thong_bao import create_notification


def tenant_only(view):
    @login_required(login_url='dang_nhap')
    @wraps(view)
    def guarded(request, *args, **kwargs):
        if request.user.is_staff or request.user.is_superuser:
            return redirect('dashboard_admin')

        tenant = NguoiThue.objects.filter(
            tai_khoan=request.user,
            dang_hoat_dong=True,
        ).first()

        if tenant is None:
            messages.error(request, 'Vui lòng cập nhật hồ sơ người thuê.')
            return redirect('cap_nhat_thong_tin')

        request.booking_tenant = tenant
        return view(request, *args, **kwargs)

    return guarded


def own_booking(request, id):
    return get_object_or_404(
        DatPhong.objects.select_related(
            'phong__co_so', 'nguoi_thue', 'hop_dong'
        ).prefetch_related(
            'giao_dich_coc', 'nguoi_di_cung_khai_bao'
        ),
        pk=id,
        nguoi_thue=request.booking_tenant,
    )


def payment_state(booking):
    attempts = list(booking.giao_dich_coc.all())
    payment = next(
        (p for p in attempts if p.active_slot == 1), None
    )
    latest = payment or max(
        attempts, key=lambda p: p.pk, default=None
    )

    reported_before_deadline = bool(
        payment
        and payment.trang_thai == 'cho_xac_nhan'
        and payment.thoi_diem_user_bao_da_thanh_toan
        and booking.han_thanh_toan_coc
        and payment.thoi_diem_user_bao_da_thanh_toan
        <= booking.han_thanh_toan_coc
    )

    expired = bool(
        booking.han_thanh_toan_coc
        and booking.han_thanh_toan_coc <= timezone.now()
        and not (
            payment and (
                payment.trang_thai == 'da_xac_nhan'
                or reported_before_deadline
            )
        )
    )

    snapshot = bool(
        booking.da_dong_y_dieu_khoan
        and booking.gia_thue_thang_tai_thoi_diem_dat is not None
    )

    status = latest.trang_thai if latest else 'legacy'
    contract = getattr(booking, 'hop_dong', None)

    labels = {
        'chua_thanh_toan': 'Chờ thanh toán',
        'cho_xac_nhan': 'Chờ quản lý xác nhận',
        'da_xac_nhan': 'Đã xác nhận cọc',
        'tu_choi': 'Cọc bị từ chối',
        'da_huy': 'Đã hủy giao dịch',
        'da_hoan_tien': 'Đã hoàn tiền',
        'da_doi_soat_thieu': 'Đang xử lý khoản tiền đã nhận',
        'da_doi_soat_mat_quyen': 'Đang xử lý khoản tiền đã nhận',
        'legacy': 'Đơn cũ - chưa có giao dịch cọc',
    }

    cancellation_requests = (
        list(getattr(booking, 'yeu_cau_huy').all())
        if hasattr(booking, 'yeu_cau_huy')
        else []
    )

    cancellation_request = next(
        (
            item for item in cancellation_requests
            if item.trang_thai == 'yeu_cau'
        ),
        None,
    )

    cancellation_request = cancellation_request or (
        cancellation_requests[0]
        if cancellation_requests else None
    )

    has_active_cancellation_request = bool(
        cancellation_request
        and cancellation_request.trang_thai == 'yeu_cau'
    )

    can_cancel = (
        booking.trang_thai == 'cho_duyet'
        and not contract
        and not any(
            p.trang_thai in (
                'cho_xac_nhan', 'da_xac_nhan', 'da_hoan_tien'
            )
            for p in attempts
        )
    )

    can_pay = (
        booking.trang_thai in tien_coc.DEPOSIT_PAYMENT_BOOKING_STATES
        and not contract
        and not has_active_cancellation_request
        and snapshot
        and not expired
        and (
            not latest
            or status in ('chua_thanh_toan', 'tu_choi')
        )
    )

    can_report_late = bool(
        expired
        and payment
        and payment.trang_thai == 'chua_thanh_toan'
        and booking.trang_thai == 'cho_duyet'
        and snapshot
    )

    evidence = getattr(latest, 'chung_tu', None) if latest else None
    can_reassess_evidence = bool(
        latest
        and latest.trang_thai == 'tu_choi'
        and evidence
        and evidence.trang_thai == 'tu_choi'
        and evidence.ly_do_ocr
        in xac_minh_chung_tu_ocr.REASSESSABLE_DEPOSIT_OCR_FAILURES
    )

    effective_status = 'expired' if expired else status
    effective_labels = {
        **labels,
        'expired': 'Hết hạn thanh toán',
    }

    can_request_cancel = bool(
        not contract
        and not has_active_cancellation_request
        and booking.trang_thai == 'cho_duyet'
        and payment
        and payment.trang_thai not in (
            'chua_thanh_toan', 'tu_choi', 'da_huy'
        )
    )

    return {
        'booking': booking,
        'payment': latest,
        'payment_status': labels[status],
        'effective_payment_status': effective_labels[effective_status],
        'effective_payment_code': effective_status,
        'expired': expired,
        'can_pay': can_pay,
        'can_report_late': can_report_late,
        'can_reassess_evidence': can_reassess_evidence,
        'can_view_qr': bool(
            payment
            and snapshot
            and booking.trang_thai in ('cho_duyet', 'da_duyet')
            and not expired
        ),
        'can_cancel': (
            can_cancel and not has_active_cancellation_request
        ),
        'contract': contract,
        'cancellation_request': cancellation_request,
        'has_active_cancellation_request': has_active_cancellation_request,
        'can_request_cancel': can_request_cancel,
    }


@tenant_only
@require_http_methods(['GET', 'POST'])
def dat_phong(request, id):
    room = get_object_or_404(
        them_giu_cho_cong_khai(queryset_phong_cong_khai()),
        pk=id,
    )
    tenant = request.booking_tenant

    identity_valid = bool(
        tenant.ho_ten.strip()
        and len(tenant.cccd) == 12
        and tenant.cccd.isascii()
        and tenant.cccd.isdigit()
        and tenant.so_dien_thoai.isdigit()
        and 9 <= len(tenant.so_dien_thoai) <= 11
    )

    if not identity_valid:
        messages.error(
            request,
            'Hồ sơ cần họ tên, CCCD 12 số và số điện thoại '
            'hợp lệ trước khi đặt phòng.',
        )
        return redirect('cap_nhat_thong_tin')

    dieu_kien = dieu_kien_o_ghep(room)

    gan_trang_thai_cong_khai(
        room,
        hop_dong_hien_tai=dieu_kien['hop_dong'],
        co_giu_cho_hop_le=room.co_giu_cho_hop_le,
    )

    selected_period = None

    if (
        request.method == 'GET'
        and (
            'ngay_nhan_phong' in request.GET
            or 'so_thang_thue' in request.GET
        )
    ):
        selected_period_form = RentalQuoteForm(request.GET)

        if selected_period_form.is_valid():
            selected_period = selected_period_form.cleaned_data

            if not dich_vu_dat_phong.room_is_bookable_for_rental(
                room,
                selected_period['ngay_nhan_phong'],
                selected_period['so_thang_thue'],
            ):
                messages.warning(
                    request,
                    'Phòng không còn phù hợp với thời gian đã chọn. '
                    'Vui lòng tìm lại.',
                )
                return redirect('danh_sach_phong')

    if (
        room.co_so.trang_thai != 'hoat_dong'
        or room.trang_thai == 'bao_tri'
        or not room.so_nguoi_toi_da
    ):
        messages.warning(
            request,
            f'Phòng hiện không thể thuê. '
            f'{room.ly_do_trang_thai_cong_khai}',
        )
        return redirect('chi_tiet_phong', id=room.pk)

    if (
        request.method == 'GET'
        and selected_period is None
        and not room.co_the_thue_cong_khai
    ):
        messages.warning(
            request,
            f'Phòng hiện không thể thuê. '
            f'{room.ly_do_trang_thai_cong_khai}',
        )
        return redirect('chi_tiet_phong', id=room.pk)

    booking_initial = selected_period or None

    form = BookingForm(
        request.POST if request.method == 'POST' else None,
        request.FILES if request.method == 'POST' else None,
        initial=booking_initial,
        capacity=room.so_nguoi_toi_da,
    )

    quote_form = RentalQuoteForm(
        request.POST if request.method == 'POST' else None,
        initial=selected_period,
    )

    companions = CompanionFormSet(
        request.POST if request.method == 'POST' else None,
        prefix='companions',
    )

    quote = None
    terms, refund, deadline, configuration_error = (
        '', None, None, ''
    )

    try:
        terms, refund = dich_vu_dat_phong.terms_policy()
        deadline = dich_vu_dat_phong.hold_deadline()
    except ValidationError:
        configuration_error = (
            'Chưa có chính sách đặt phòng được cấu hình. '
            'Vui lòng liên hệ quản lý.'
        )

    if (
        request.method == 'POST'
        and request.POST.get('action') == 'preview_quote'
    ):
        if quote_form.is_valid():
            try:
                quote = dich_vu_dat_phong.rental_quote(
                    room=room,
                    checkin=quote_form.cleaned_data['ngay_nhan_phong'],
                    months=quote_form.cleaned_data['so_thang_thue'],
                    tenant=tenant,
                    uu_dai=(
                        '' if request.POST.get('uu_dai') == 'none'
                        else request.POST.get('uu_dai', '')
                    ),
                    minh_chung_sinh_vien=request.FILES.get(
                        'minh_chung_sinh_vien'
                    ),
                )
            except ValidationError as exc:
                form.add_error(None, exc.messages)

    elif (
        request.method == 'POST'
        and request.POST.get('action') == 'prepare_occupants'
    ):
        try:
            count = int(
                request.POST.get('so_nguoi_o', '1')
            ) - 1

            if not 0 <= count < min(room.so_nguoi_toi_da, 101):
                raise ValueError

            fields = (
                'ho_ten', 'ngay_sinh', 'gioi_tinh',
                'cccd', 'so_dien_thoai', 'email',
                'quan_he', 'ghi_chu',
            )

            initial = [
                {
                    key: request.POST.get(
                        f'companions-{i}-{key}', ''
                    )
                    for key in fields
                }
                for i in range(count)
            ]

            companions = CompanionFormSet(
                initial=initial,
                prefix='companions',
            )

            form = BookingForm(
                initial=request.POST,
                capacity=room.so_nguoi_toi_da,
            )

        except (TypeError, ValueError):
            form.is_valid()
            form.add_error(
                'so_nguoi_o',
                'Số người không hợp lệ hoặc vượt sức chứa.',
            )

    elif request.method == 'POST':
        form_valid = form.is_valid()
        companions_valid = companions.is_valid()

        if form_valid and companions_valid:
            data = form.cleaned_data

            occupants = [
                {
                    k: v
                    for k, v in f.cleaned_data.items()
                    if k != 'DELETE'
                }
                for f in companions.forms
                if (
                    f.cleaned_data
                    and not f.cleaned_data.get('DELETE')
                )
            ]

            if len(occupants) + 1 != data['so_nguoi_o']:
                form.add_error(
                    'so_nguoi_o',
                    'Danh sách người đi cùng phải đúng số người '
                    'đã chọn, không gồm người thuê chính.',
                )
            else:
                try:
                    with transaction.atomic():
                        booking = dich_vu_dat_phong.create_booking(
                            actor=request.user,
                            room_id=room.pk,
                            checkin=data['ngay_nhan_phong'],
                            months=data['so_thang_thue'],
                            people=data['so_nguoi_o'],
                            companions=occupants,
                            accept_terms=data['da_dong_y_dieu_khoan'],
                            allow_sharing=data['dong_y_nhan_yeu_cau_ghep'],
                            note=data['ghi_chu'],
                            reviewed_quote={
                                key: request.POST.get(key, '')
                                for key in (
                                    'quote_monthly_rent',
                                    'quote_deposit',
                                )
                            },
                            uu_dai=data.get('uu_dai', ''),
                            minh_chung_sinh_vien=data.get(
                                'minh_chung_sinh_vien'
                            ),
                        )

                        tien_coc.get_or_create_deposit(
                            actor=request.user,
                            booking_id=booking.pk,
                        )

                        NhatKyThaoTac.objects.create(
                            nguoi_thuc_hien=request.user,
                            hanh_dong='tao',
                            module='Dat phong',
                            doi_tuong='DatPhong',
                            doi_tuong_id=booking.pk,
                            tieu_de=(
                                f'Gửi yêu cầu {booking.ma_hien_thi}'
                            ),
                            du_lieu_moi={
                                'so_nguoi_o': booking.so_nguoi_o,
                            },
                        )

                    transaction.on_commit(
                        lambda: notify_admins(
                            booking=booking,
                            event='BOOKING_SUBMITTED',
                            title='Yêu cầu đặt phòng mới',
                            text=(
                                f'{booking.ma_hien_thi}: '
                                f'khách thuê đã gửi yêu cầu đặt phòng '
                                f'{booking.phong.so_phong}; cần xem xét.'
                            ),
                            url=reverse(
                                'chi_tiet_dat_phong',
                                args=[booking.pk],
                            ),
                        ),
                        robust=True,
                    )

                    return redirect(
                        'thanh_toan_coc_cua_toi',
                        id=booking.pk,
                    )

                except ValidationError as exc:
                    form.add_error(None, exc.messages)

                except IntegrityError:
                    form.add_error(
                        None,
                        'Yêu cầu vừa thay đổi. '
                        'Vui lòng kiểm tra lại phòng và thử lại.',
                    )

    # Admin policies are the only pricing source. This is display-only;
    # rental_quote/create_booking revalidate server-side at every submission.
    proposed_checkin = (
        quote_form.cleaned_data.get('ngay_nhan_phong')
        if quote_form.is_bound and quote_form.is_valid()
        else (selected_period or {}).get('ngay_nhan_phong')
    )
    if not hasattr(proposed_checkin, 'year'):
        proposed_checkin = timezone.localdate()
    discount_labels = dich_vu_dat_phong.mo_ta_uu_dai_dat_phong(
        checkin=proposed_checkin,
    )

    return render(
        request,
        'core/tenant/booking/create.html',
        {
            'phong': room,
            'nguoi_thue': tenant,
            'form': form,
            'companions': companions,
            'terms': terms,
            'refund': refund,
            'deadline': deadline,
            'configuration_error': configuration_error,
            'quote_form': quote_form,
            'quote': quote,
            'discount_labels': discount_labels,
            'expected_refund': (
                room.tien_coc_mac_dinh * refund / 100
                if refund is not None
                else None
            ),
        },
    )


@tenant_only
@require_http_methods(['GET'])
def dat_phong_cua_toi(request):
    bookings = DatPhong.objects.filter(
        nguoi_thue=request.booking_tenant
    ).select_related(
        'phong__co_so', 'hop_dong'
    )

    bookings = bookings.prefetch_related(
        'giao_dich_coc'
    ).order_by('-ngay_dat', '-pk')

    rows = [
        payment_state(booking)
        for booking in bookings
    ]

    selected = request.GET.get('status', '')

    filters = {
        'unpaid': lambda r: r['can_pay'],
        'pending': lambda r: (
            r['payment']
            and r['payment'].trang_thai == 'cho_xac_nhan'
        ),
        'confirmed': lambda r: (
            r['booking'].trang_thai == 'da_duyet'
            or (
                r['payment']
                and r['payment'].trang_thai == 'da_xac_nhan'
            )
        ),
        'rejected': lambda r: (
            r['booking'].trang_thai == 'tu_choi'
            or (
                r['payment']
                and r['payment'].trang_thai == 'tu_choi'
            )
        ),
        'cancelled': lambda r: (
            r['booking'].trang_thai == 'da_huy'
        ),
        'expired': lambda r: (
            r['expired']
            and r['booking'].trang_thai == 'cho_duyet'
        ),
    }

    if selected in filters:
        rows = [
            row for row in rows
            if filters[selected](row)
        ]

    page = Paginator(rows, 20).get_page(
        request.GET.get('page')
    )

    return render(
        request,
        'core/tenant/booking/list.html',
        {
            'rows': page,
            'selected': selected,
            'rooms_url': reverse('danh_sach_phong'),
        },
    )


@tenant_only
@require_http_methods(['GET'])
def chi_tiet_dat_phong_cua_toi(request, id):
    return render(
        request,
        'core/tenant/booking/detail.html',
        payment_state(own_booking(request, id)),
    )


@tenant_only
@require_http_methods(['GET', 'POST'])
def thanh_toan_coc_cua_toi(request, id):
    booking = own_booking(request, id)
    state = payment_state(booking)
    payment = state['payment']

    error, ocr_failure = '', ''

    if request.method == 'POST':
        try:
            with transaction.atomic():
                action = request.POST.get('action')

                if action == 'start':
                    tien_coc.get_or_create_deposit(
                        actor=request.user,
                        booking_id=booking.pk,
                    )
                    return redirect(
                        'thanh_toan_coc_cua_toi',
                        id=booking.pk,
                    )

                if action == 'retry':
                    if (
                        not state['can_pay']
                        or not payment
                        or payment.trang_thai != 'tu_choi'
                    ):
                        raise ValidationError(
                            'Không thể tạo lại giao dịch '
                            'ở trạng thái này.'
                        )

                    tien_coc.get_or_create_deposit(
                        actor=request.user,
                        booking_id=booking.pk,
                    )
                    return redirect(
                        'thanh_toan_coc_cua_toi',
                        id=booking.pk,
                    )

                if action == 'reassess':
                    if not state['can_reassess_evidence']:
                        raise ValidationError(
                            'Chứng từ này không đủ điều kiện kiểm tra lại.'
                        )
                    result = (
                        xac_minh_chung_tu_ocr
                        .reassess_rejected_deposit_evidence(
                            actor=request.user,
                            payment_id=payment.pk,
                            evidence_id=payment.chung_tu.pk,
                        )
                    )
                    if isinstance(result, str):
                        messages.error(
                            request,
                            xac_minh_chung_tu_ocr
                            .DEPOSIT_FAILURE_MESSAGES[result],
                        )
                    else:
                        messages.success(
                            request,
                            'Đã kiểm tra lại chứng từ. Đang chờ quản lý đối soát tiền thực nhận.',
                        )
                    return redirect(
                        'thanh_toan_coc_cua_toi',
                        id=booking.pk,
                    )

                is_late_report = action == 'report_late'

                if (
                    action not in ('report', 'report_late')
                    or not payment
                    or payment.active_slot != 1
                    or payment.phuong_thuc != 'chuyen_khoan'
                ):
                    raise ValidationError(
                        'Giao dịch không hỗ trợ hành động này.'
                    )

                if (
                    is_late_report
                    and not state['can_report_late']
                ):
                    raise ValidationError(
                        'Giao dịch này không còn nhận '
                        'báo chuyển khoản muộn.'
                    )

                locked = tien_coc.locked_booking(booking.pk)

                current = (
                    locked.giao_dich_coc
                    .select_for_update()
                    .get(pk=payment.pk)
                )

                first_report = (
                    current.trang_thai == 'chua_thanh_toan'
                )

                if not first_report:
                    raise ValidationError(
                        'Yêu cầu đối soát cọc đã được gửi trước đó.'
                    )

                with chung_tu_thanh_toan.atomic_invoice_attempt_submission() as created_evidence:
                    evidence = chung_tu_thanh_toan.create_for_deposit(
                        actor=request.user,
                        payment=current,
                        uploaded=request.FILES.get('anh_chung_tu'),
                    )
                    created_evidence.append(evidence)

                    tien_coc.report_paid(
                        actor=request.user,
                        payment_id=current.pk,
                        bank_transaction=request.POST.get(
                            'ma_giao_dich', ''
                        ).strip(),
                        allow_late_report=is_late_report,
                    )

                if is_late_report:
                    create_notification(
                        recipient=request.booking_tenant,
                        notice_type='dat_phong',
                        title='Đã gửi báo chuyển tiền cọc',
                        text=(
                            f'{booking.ma_hien_thi} đang chờ '
                            'quản lý đối soát.'
                        ),
                        reference=(
                            f'COC_REPORT:{current.pk}:TENANT'
                        ),
                        url=reverse(
                            'thanh_toan_coc_cua_toi',
                            args=[booking.pk],
                        ),
                    )

                    notify_admins(
                        booking=locked,
                        event=f'DEPOSIT_REPORT:{current.pk}',
                        title='Yêu cầu đối soát cọc',
                        text=(
                            f'{booking.ma_hien_thi}: User báo chuyển '
                            f'{current.so_tien} đồng, chờ xác nhận. '
                            f'Mã: {current.ma_hien_thi}.'
                        ),
                        url=reverse(
                            'chi_tiet_dat_phong',
                            args=[locked.pk],
                        ),
                    )

                    messages.success(
                        request,
                        'Đã gửi báo chuyển khoản muộn để quản lý '
                        'kiểm tra; báo muộn không khôi phục quyền '
                        'giữ phòng.',
                    )

                if not is_late_report:
                    result = (
                        xac_minh_chung_tu_ocr
                        .assess_and_confirm_deposit(
                            actor=request.user,
                            payment_id=current.pk,
                            evidence_id=evidence.pk,
                            uploaded=request.FILES.get(
                                'anh_chung_tu'
                            ),
                        )
                    )

                    if isinstance(result, str):
                        ocr_failure = (
                            xac_minh_chung_tu_ocr
                            .DEPOSIT_FAILURE_MESSAGES[result]
                        )
                    else:
                        messages.success(
                            request,
                            'Đã kiểm tra chứng từ. Đang chờ quản lý đối soát tiền thực nhận.',
                        )

            if not ocr_failure:
                return redirect(
                    'thanh_toan_coc_cua_toi',
                    id=booking.pk,
                )

            error = ocr_failure
            booking = own_booking(request, id)
            state = payment_state(booking)
            payment = state['payment']

        except ValidationError as exc:
            error = ' '.join(exc.messages)
            booking = own_booking(request, id)
            state = payment_state(booking)
            payment = state['payment']

    # QR instructions come only from a verified payOS order.

    if payment and payment.trang_thai == 'da_xac_nhan':
        error = ''

    return render_checkout(request, booking=booking, booking_state=state, support={'error': error})


@tenant_only
@require_http_methods(['GET', 'POST'])
def huy_dat_phong_cua_toi(request, id):
    booking = own_booking(request, id)

    if request.method != 'POST':
        return redirect(
            'chi_tiet_dat_phong_cua_toi',
            id=booking.pk,
        )

    try:
        had_active_request = (
            YeuCauHuyDatPhong.objects.filter(
                dat_phong=booking,
                trang_thai='yeu_cau',
            ).exists()
        )

        was_cancelled = (
            booking.trang_thai == 'da_huy'
        )

        result = dich_vu_dat_phong.cancel_booking(
            actor=request.user,
            booking_id=booking.pk,
            reason=request.POST.get(
                'ly_do_huy', ''
            ).strip(),
        )

        detail_url = reverse(
            'chi_tiet_dat_phong_cua_toi',
            args=[booking.pk],
        )

        if (
            result.trang_thai == 'da_huy'
            and not was_cancelled
        ):
            transaction.on_commit(
                lambda: notify_tenant_booking_event(
                    booking=booking,
                    event='CANCELLED_UNPAID',
                    title='Đặt phòng đã được hủy',
                    text=(
                        f'Đặt phòng {booking.ma_hien_thi} '
                        'đã được hủy.'
                    ),
                    url=detail_url,
                ),
                robust=True,
            )

        elif not had_active_request:
            transaction.on_commit(
                lambda: notify_admins(
                    booking=booking,
                    event=(
                        f'CANCELLATION_REQUEST:{result.pk}'
                    ),
                    title='Yêu cầu hủy đặt phòng',
                    text=(
                        'Khách thuê đã gửi yêu cầu hủy '
                        f'đặt phòng {booking.ma_hien_thi}; '
                        'cần xem xét.'
                    ),
                    url=reverse(
                        'chi_tiet_dat_phong',
                        args=[booking.pk],
                    ),
                ),
                robust=True,
            )

        messages.success(
            request,
            (
                'Đã hủy yêu cầu. Không xóa lịch sử giao dịch.'
                if result.trang_thai == 'da_huy'
                else (
                    'Đã gửi yêu cầu xử lý hủy cho quản lý. '
                    'Đơn và cọc giữ nguyên chờ đối soát; '
                    'không tự hoàn tiền.'
                )
            ),
        )

    except ValidationError as exc:
        messages.warning(
            request,
            ' '.join(exc.messages),
        )

    return redirect(
        'chi_tiet_dat_phong_cua_toi',
        id=booking.pk,
    )

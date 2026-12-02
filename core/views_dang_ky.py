"""Nghiep vu dang ky."""
import re
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

from core.booking_identifiers import normalize_cccd
from core.dich_vu.yeu_cau_xac_minh_danh_tinh import (
    resident_registration_context, submit_claim,
)
from core.models import NguoiThue


def _normalize_phone_number(raw_phone):
    if raw_phone is None:
        return ""
    normalized = re.sub(r"[\s().-]+", "", raw_phone).strip()
    if normalized.startswith("+84"):
        return "0" + normalized[3:]
    if normalized.startswith("84"):
        return "0" + normalized[2:]
    return normalized


def _is_valid_phone_number(raw_phone):
    normalized = _normalize_phone_number(raw_phone)
    return bool(re.fullmatch(r"0[3-9]\d{8}", normalized))


def _safe_next_url(request, next_url):
    if not (next_url and next_url.startswith("/") and not next_url.startswith("//")):
        return ""
    if not url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return ""
    return next_url


def _modal_context(request):
    if request.POST.get("auth_context") != "booking":
        return {"auth_context": "", "auth_room": ""}
    return {
        "auth_context": "booking",
        "auth_room": request.POST.get("auth_room", "").strip()[:20],
    }


def _modal_failure_response(request, *, next_url, form_data, field_errors, error):
    """Return a failed modal registration to its safe originating page."""
    if request.POST.get("auth_modal") != "1":
        return None
    return_to = _safe_next_url(request, request.POST.get("return_to", "").strip())
    if not return_to:
        return None
    request.session["auth_modal_state"] = {
        "mode": "register",
        "next": next_url,
        "form_data": form_data,
        "errors": field_errors,
        "summary": error,
        **_modal_context(request),
    }
    return redirect(return_to)


def _build_registration_errors(post_data):
    field_errors = {}
    username = (post_data.get("username") or "").strip()
    password = post_data.get("password") or ""
    confirm_password = (
        post_data.get("password_confirm")
        or post_data.get("confirm_password")
        or post_data.get("xac_nhan_mat_khau")
        or ""
    )
    ho_ten = (post_data.get("ho_ten") or "").strip()
    so_dien_thoai = (post_data.get("so_dien_thoai") or "").strip()
    email = (post_data.get("email") or "").strip()
    cccd = normalize_cccd(post_data.get("cccd") or "")

    if not username:
        field_errors["username"] = "Vui lòng nhập tên đăng nhập."
    else:
        try:
            User._meta.get_field("username").clean(username, None)
        except DjangoValidationError as exc:
            field_errors["username"] = "; ".join(exc.messages)
        else:
            if User.objects.filter(username__iexact=username).exists():
                field_errors["username"] = "Tên đăng nhập đã tồn tại."

    if not ho_ten:
        field_errors["ho_ten"] = "Vui lòng nhập họ và tên."

    if not so_dien_thoai:
        field_errors["so_dien_thoai"] = "Vui lòng nhập số điện thoại."
    else:
        normalized_phone = _normalize_phone_number(so_dien_thoai)
        if not _is_valid_phone_number(so_dien_thoai):
            field_errors["so_dien_thoai"] = "Số điện thoại không đúng định dạng."
        elif NguoiThue.objects.filter(so_dien_thoai=normalized_phone).exists():
            field_errors["so_dien_thoai"] = "Số điện thoại đã được đăng ký."

    if not email:
        field_errors["email"] = "Vui lòng nhập email."
    else:
        try:
            validate_email(email)
        except DjangoValidationError:
            field_errors["email"] = "Email không đúng định dạng."
        else:
            normalized_email = email.strip()
            if User.objects.filter(email__iexact=normalized_email).exists() or NguoiThue.objects.filter(email__iexact=normalized_email).exists():
                field_errors["email"] = "Email đã được đăng ký."

    if not password:
        field_errors["password"] = "Vui lòng nhập mật khẩu."
    elif not confirm_password:
        field_errors["password_confirm"] = "Vui lòng xác nhận mật khẩu."
    elif password != confirm_password:
        field_errors["password_confirm"] = "Xác nhận mật khẩu không khớp."
    else:
        try:
            validate_password(password, user=User(username=username or "guest"))
        except DjangoValidationError as exc:
            field_errors["password"] = "; ".join(exc.messages)

    if not cccd:
        field_errors["cccd"] = "Vui lòng nhập CCCD."
    else:
        if not re.fullmatch(r"\d{12}", cccd):
            field_errors["cccd"] = "CCCD phải gồm 12 chữ số."
        elif NguoiThue.objects.filter(cccd=cccd).exists():
            field_errors["cccd"] = "CCCD đã được đăng ký."

    return {
        "username": username,
        "ho_ten": ho_ten,
        "so_dien_thoai": so_dien_thoai,
        "email": email,
        "cccd": cccd,
    }, field_errors


def _build_resident_registration_errors(post_data):
    """Validate credentials only; the resident identity already exists."""
    field_errors = {}
    username = (post_data.get("username") or "").strip()
    password = post_data.get("password") or ""
    confirm_password = (
        post_data.get("password_confirm")
        or post_data.get("confirm_password")
        or post_data.get("xac_nhan_mat_khau")
        or ""
    )
    if not username:
        field_errors["username"] = "Vui lòng nhập tên đăng nhập."
    else:
        try:
            User._meta.get_field("username").clean(username, None)
        except DjangoValidationError as exc:
            field_errors["username"] = "; ".join(exc.messages)
        else:
            if User.objects.filter(username__iexact=username).exists():
                field_errors["username"] = "Tên đăng nhập đã tồn tại."
    if not password:
        field_errors["password"] = "Vui lòng nhập mật khẩu."
    elif not confirm_password:
        field_errors["password_confirm"] = "Vui lòng xác nhận mật khẩu."
    elif password != confirm_password:
        field_errors["password_confirm"] = "Xác nhận mật khẩu không khớp."
    else:
        try:
            validate_password(password, user=User(username=username or "guest"))
        except DjangoValidationError as exc:
            field_errors["password"] = "; ".join(exc.messages)
    return {"username": username}, field_errors


def _resident_registration_template_context(*, next_url, code, resident, form_data=None, field_errors=None, error=""):
    return {
        "next": next_url,
        "resident_mode": True,
        "resident_invitation": code,
        "resident_name": resident.ho_ten if resident else "",
        "resident_invitation_invalid": resident is None,
        "form_data": form_data or {},
        "field_errors": field_errors or {},
        "resident_error": error,
    }


def dang_ky(request):
    if request.user.is_authenticated:
        if request.user.is_staff or request.user.is_superuser:
            return redirect("dashboard_admin")

        next_url = _safe_next_url(request, request.GET.get("next", "").strip())
        if next_url:
            return redirect(next_url)
        return redirect("tai_khoan")

    next_url = _safe_next_url(request, (
        request.POST.get("next", "").strip()
        or request.GET.get("next", "").strip()
    ))

    resident_code = (
        request.POST.get("resident_invitation", "").strip()
        if request.method == "POST"
        else request.GET.get("resident_invitation", "").strip()
    )
    resident = resident_registration_context(code=resident_code) if resident_code else None

    if resident_code:
        if not resident:
            return render(
                request,
                "core/dang_ky.html",
                _resident_registration_template_context(
                    next_url=next_url, code=resident_code, resident=None,
                    error="Liên kết này không còn hợp lệ.",
                ),
                status=400,
            )
        if request.method == "POST":
            form_data, field_errors = _build_resident_registration_errors(request.POST)
            context = _resident_registration_template_context(
                next_url=next_url, code=resident_code, resident=resident,
                form_data=form_data, field_errors=field_errors,
            )
            if field_errors:
                messages.error(request, "Vui lòng kiểm tra lại thông tin đăng ký.")
                return render(request, "core/dang_ky.html", context)
            try:
                with transaction.atomic():
                    user = User.objects.create_user(
                        username=form_data["username"],
                        password=request.POST.get("password") or "",
                    )
                    if not submit_claim(actor=user, code=resident_code):
                        raise DjangoValidationError("Resident invitation can no longer be claimed.")
            except (IntegrityError, DjangoValidationError):
                context["resident_error"] = "Liên kết này không còn hợp lệ. Vui lòng liên hệ người thuê chính."
                return render(request, "core/dang_ky.html", context, status=400)
            messages.success(request, "Tạo tài khoản thành công. Tài khoản đã được liên kết với hồ sơ cư trú của bạn.")
            return redirect("dang_nhap")
        return render(
            request,
            "core/dang_ky.html",
            _resident_registration_template_context(
                next_url=next_url, code=resident_code, resident=resident,
            ),
        )

    if request.method == "POST":
        form_data, field_errors = _build_registration_errors(request.POST)
        context = {
            "next": next_url,
            "form_data": form_data,
            "field_errors": field_errors,
        }

        if field_errors:
            modal_response = _modal_failure_response(
                request,
                next_url=next_url,
                form_data=form_data,
                field_errors=field_errors,
                error="Vui lòng kiểm tra lại thông tin đăng ký.",
            )
            if modal_response:
                return modal_response
            messages.error(request, "Vui lòng kiểm tra lại thông tin đăng ký.")
            return render(request, "core/dang_ky.html", context)

        username = form_data["username"]
        password = request.POST.get("password") or ""
        ho_ten = form_data["ho_ten"]
        so_dien_thoai = _normalize_phone_number(form_data["so_dien_thoai"])
        email = form_data["email"]
        cccd = normalize_cccd(form_data["cccd"])

        try:
            with transaction.atomic():
                user = User.objects.create_user(
                    username=username,
                    email=email,
                    password=password,
                )
                NguoiThue.objects.create(
                    tai_khoan=user,
                    ho_ten=ho_ten,
                    so_dien_thoai=so_dien_thoai,
                    email=email,
                    cccd=cccd,
                    trang_thai_luu_tru="tam_vang",
                )
        except IntegrityError:
            modal_response = _modal_failure_response(
                request,
                next_url=next_url,
                form_data=form_data,
                field_errors={},
                error="Đăng ký không thành công do dữ liệu trùng hoặc không hợp lệ.",
            )
            if modal_response:
                return modal_response
            messages.error(request, "Đăng ký không thành công do dữ liệu trùng hoặc không hợp lệ.")
            return render(request, "core/dang_ky.html", context)

        messages.success(request, "Đăng ký tài khoản thành công.")
        if request.POST.get("auth_modal") == "1":
            return_to = _safe_next_url(request, request.POST.get("return_to", "").strip())
            if return_to:
                request.session["auth_modal_state"] = {
                    "mode": "login",
                    "next": next_url,
                    "form_data": {},
                    "errors": {},
                    "registration_success": "Tạo tài khoản thành công. Đăng nhập để tiếp tục đặt phòng.",
                    **_modal_context(request),
                }
                return redirect(return_to)
        if next_url:
            return redirect(f"{reverse('dang_nhap')}?{urlencode({'next': next_url})}")
        return redirect("dang_nhap")

    return render(
        request,
        "core/dang_ky.html",
        {
            "next": next_url,
            "form_data": {},
            "field_errors": {},
        }
    )

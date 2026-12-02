"""Nghiep vu dang nhap."""
from django.contrib import messages
from django.contrib.auth import (
    authenticate,
    login,
    logout,
    update_session_auth_hash,
)
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from core.dich_vu.phan_giai_danh_tinh_cu_dan import resolve_verified_resident_identity


def _safe_next_url(request, next_url):
    if not (
        next_url
        and next_url.startswith("/")
        and not next_url.startswith("//")
    ):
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


def _modal_failure_response(request, *, next_url, username, error):
    """Return a failed modal login to its safe originating public page."""
    if request.POST.get("auth_modal") != "1":
        return None
    return_to = _safe_next_url(request, request.POST.get("return_to", "").strip())
    if not return_to:
        return None
    request.session["auth_modal_state"] = {
        "mode": "login",
        "next": next_url,
        "form_data": {"username": username},
        "errors": {},
        "login_error": error,
        **_modal_context(request),
    }
    return redirect(return_to)


def _resident_landing(user):
    """Return the safe residency landing only for a canonical linked resident."""
    return "luu_tru_cua_toi" if resolve_verified_resident_identity(user).thanh_cong else ""


def dang_nhap(request):

    # -----------------------------------------------------
    # NẾU ĐÃ ĐĂNG NHẬP
    # -----------------------------------------------------

    if request.user.is_authenticated:

        if (
            request.user.is_staff
            or request.user.is_superuser
        ):
            return redirect(
                "dashboard_admin"
            )

        resident_landing = _resident_landing(request.user)
        if resident_landing:
            return redirect(resident_landing)

        next_url = _safe_next_url(
            request,
            request.GET.get("next", "").strip(),
        )

        if next_url:
            return redirect(
                next_url
            )

        return redirect(
            "tai_khoan"
        )

    # -----------------------------------------------------
    # LẤY TRANG CẦN QUAY LẠI
    # -----------------------------------------------------

    next_url = _safe_next_url(
        request,
        request.POST.get("next", "").strip()
        or request.GET.get("next", "").strip(),
    )

    # -----------------------------------------------------
    # POST
    # -----------------------------------------------------

    if request.method == "POST":

        username = request.POST.get(
            "username",
            ""
        ).strip()

        password = request.POST.get(
            "password",
            ""
        )

        if not username or not password:

            modal_response = _modal_failure_response(
                request,
                next_url=next_url,
                username=username,
                error="Vui lòng nhập đầy đủ tên đăng nhập và mật khẩu.",
            )
            if modal_response:
                return modal_response

            messages.error(
                request,
                "Vui lòng nhập đầy đủ tên đăng nhập và mật khẩu."
            )

            return render(
                request,
                "core/dang_nhap.html",
                {
                    "next": next_url,
                    "username": username,
                }
            )

        user = authenticate(
            request,
            username=username,
            password=password
        )

        if user is not None:

            login(
                request,
                user
            )

            # -------------------------------------------------
            # ADMIN
            # -------------------------------------------------

            if (
                user.is_staff
                or user.is_superuser
            ):

                return redirect(
                    "dashboard_admin"
                )

            resident_landing = _resident_landing(user)
            if resident_landing:
                return redirect(resident_landing)

            # -------------------------------------------------
            # USER - QUAY LẠI TRANG TRƯỚC ĐÓ
            # -------------------------------------------------

            if next_url:

                return redirect(
                    next_url
                )

            return redirect(
                "tai_khoan"
            )

        modal_response = _modal_failure_response(
            request,
            next_url=next_url,
            username=username,
            error="Tên đăng nhập hoặc mật khẩu không đúng.",
        )
        if modal_response:
            return modal_response

        messages.error(
            request,
            "Tên đăng nhập hoặc mật khẩu không đúng."
        )

        return render(
            request,
            "core/dang_nhap.html",
            {
                "next": next_url,
                "username": username,
            }
        )

    # -----------------------------------------------------
    # GET
    # -----------------------------------------------------

    return render(
        request,
        "core/dang_nhap.html",
        {
            "next": next_url,
        }
    )


@require_POST
def dang_xuat(request):

    logout(request)

    return redirect(
        "home"
    )

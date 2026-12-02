"""POST-only tenant endpoint for one-time co-tenant credential handover."""

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from core.dich_vu.cap_tai_khoan_nguoi_o_cung import (
    AccountAlreadyHandedOff,
    ExistingAccountLinked,
    handover_account_for_residency,
)


def _private_json(payload, *, status):
    response = JsonResponse(payload, status=status)
    response["Cache-Control"] = "no-store, max-age=0"
    response["Pragma"] = "no-cache"
    response["Referrer-Policy"] = "no-referrer"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@login_required(login_url="dang_nhap")
@require_POST
def cap_tai_khoan_nguoi_o_cung(request, contract_id, residency_id):
    try:
        credentials = handover_account_for_residency(
            contract_id=contract_id,
            residency_id=residency_id,
            actor=request.user,
        )
    except PermissionDenied:
        # Do not reveal whether another tenant's contract/residency exists.
        return _private_json(
            {"ok": False, "code": "not_found"},
            status=404,
        )
    except AccountAlreadyHandedOff:
        return _private_json(
            {"ok": False, "code": "already_handed_off"},
            status=409,
        )
    except ExistingAccountLinked:
        return _private_json(
            {"ok": False, "code": "existing_account"},
            status=409,
        )
    except ValidationError:
        return _private_json(
            {"ok": False, "code": "not_eligible"},
            status=409,
        )

    # The service transaction has committed before this response is built.
    return _private_json(
        {
            "ok": True,
            "username": credentials.username,
            "password": credentials.password,
        },
        status=200,
    )

"""Boundary for the official payOS SDK. No provider calls at import time."""
from urllib.parse import urlsplit
import logging
import unicodedata

logger = logging.getLogger(__name__)

from django.conf import settings
from django.core.exceptions import ValidationError


class PayOSUnavailable(Exception):
    pass


class PayOSOrderNotFound(PayOSUnavailable):
    pass


class PayOSInvalidSignature(Exception):
    pass


def return_origin():
    value = settings.PAYOS_RETURN_ORIGIN
    url = urlsplit(value)
    if (url.scheme != "https" or not url.hostname or url.username or url.password
            or url.path not in ("", "/") or url.query or url.fragment):
        raise ValidationError("Chưa cấu hình HTTPS cho payOS.")
    return value.rstrip("/")


class PayOSGateway:
    def _client(self):
        if not settings.PAYOS_ENABLED:
            raise PayOSUnavailable
        try:
            from payos import PayOS
        except ImportError:
            raise PayOSUnavailable from None
        return PayOS(client_id=settings.PAYOS_CLIENT_ID, api_key=settings.PAYOS_API_KEY,
                     checksum_key=settings.PAYOS_CHECKSUM_KEY, timeout=15, max_retries=0)

    def create(self, *, order, path):
        from payos.types import CreatePaymentLinkRequest

        destination = return_origin() + path
        request = CreatePaymentLinkRequest(
            order_code=order.order_code, amount=order.requested_amount,
            description=(
                f"THANH TOAN TIEN COC {order.deposit_id}"
                if order.deposit_id
                else f"THANH TOAN HOA DON {order.invoice_id}"
            ), return_url=destination, cancel_url=destination,
            **({"expired_at": int(order.expires_at.timestamp())}
               if order.expires_at is not None else {}),
        )
        return self._api(lambda client: client.payment_requests.create(request))

    def status(self, order_code):
        return self._api(
            lambda client: client.payment_requests.get(order_code),
            lookup=True,
        )

    def cancel(self, order_code):
        return self._api(lambda client: client.payment_requests.cancel(order_code, "NDT MOTEL"))

    def _api(self, operation, *, lookup=False):
        from payos import PayOSError

        try:
            with self._client() as client:
                return operation(client)
        except (PayOSError, OSError, ValueError) as exc:
            code = str(getattr(exc, "error_code", ""))
            status = getattr(exc, "status_code", None)
            desc = getattr(exc, "error_desc", "") or ""

            normalized = "".join(
                char for char in unicodedata.normalize(
                    "NFD", str(desc).casefold()
                )
                if unicodedata.category(char) != "Mn"
            ).replace("\u0111", "d")

            normalized = " ".join(
                normalized.strip().rstrip(".!").split()
            )

            missing = (
                lookup
                and status == 200
                and code == "101"
                and normalized in {
                    "don hang khong ton tai",
                    "ma thanh toan khong ton tai",
                    "khong tim thay don hang",
                    "payment link not found",
                    "order not found",
                    "order does not exist",
                    "payment request not found",
                    "link thanh toan khong ton tai",
                    "khong tim thay link thanh toan",
                }
            )

            logger.warning(
                "PAYOS_API_FAILURE type=%s http=%s code=%s "
                "lookup=%s confirmed_missing=%s",
                type(exc).__name__,
                status,
                code if code.isdigit() else "unknown",
                lookup,
                missing,
            )

            if missing:
                raise PayOSOrderNotFound from None

            raise PayOSUnavailable from None

    def verify(self, body):
        from payos import WebhookError

        try:
            with self._client() as client:
                return client.webhooks.verify(body)
        except (WebhookError, ValueError, TypeError):
            raise PayOSInvalidSignature from None

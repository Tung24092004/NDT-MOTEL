from django.conf import settings
from django.core.files.storage import FileSystemStorage


class PrivatePaymentEvidenceStorage(FileSystemStorage):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("location", settings.PRIVATE_PAYMENT_EVIDENCE_ROOT)
        kwargs.setdefault("base_url", None)
        super().__init__(*args, **kwargs)


private_payment_evidence_storage = PrivatePaymentEvidenceStorage()


class PrivatePaymentDemoEvidenceStorage(FileSystemStorage):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("location", settings.PRIVATE_PAYMENT_DEMO_EVIDENCE_ROOT)
        kwargs.setdefault("base_url", None)
        super().__init__(*args, **kwargs)


private_payment_demo_evidence_storage = PrivatePaymentDemoEvidenceStorage()


class PrivateCoTenantIdentityEvidenceStorage(FileSystemStorage):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("location", settings.PRIVATE_COTENANT_IDENTITY_EVIDENCE_ROOT)
        kwargs.setdefault("base_url", None)
        super().__init__(*args, **kwargs)


private_cotenant_identity_evidence_storage = PrivateCoTenantIdentityEvidenceStorage()


class PrivateBookingDiscountEvidenceStorage(FileSystemStorage):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("location", settings.PRIVATE_BOOKING_DISCOUNT_EVIDENCE_ROOT)
        kwargs.setdefault("base_url", None)
        super().__init__(*args, **kwargs)


private_booking_discount_evidence_storage = PrivateBookingDiscountEvidenceStorage()


class PrivateCCCDStorage(FileSystemStorage):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("location", settings.PRIVATE_CCCD_ROOT)
        kwargs.setdefault("base_url", None)
        super().__init__(*args, **kwargs)

    def url(self, name):
        raise ValueError("Private CCCD files do not have public URLs.")


private_cccd_storage = PrivateCCCDStorage()

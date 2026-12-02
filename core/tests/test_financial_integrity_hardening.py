import threading

from django.core.exceptions import ValidationError
from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase, skipUnlessDBFeature

from core.dich_vu.claim_giao_dich_ngan_hang import claim_outbound_transaction
from core.models import ClaimGiaoDichNganHang


class OutboundRefundClaimTests(TestCase):
    def test_same_target_retry_is_idempotent_and_other_target_is_blocked(self):
        first = claim_outbound_transaction(
            reference=" refund-001 ",
            source="hoan_du_hoa_don",
            target="invoice_excess:1",
        )
        retry = claim_outbound_transaction(
            reference="REFUND-001",
            source="hoan_du_hoa_don",
            target="invoice_excess:1",
        )
        self.assertEqual(retry.pk, first.pk)
        with self.assertRaises(ValidationError):
            claim_outbound_transaction(
                reference="refund-001",
                source="hoan_coc_tra_phong",
                target="checkout_deposit:9",
            )
        self.assertEqual(ClaimGiaoDichNganHang.objects.count(), 1)


@skipUnlessDBFeature("has_select_for_update")
class OutboundRefundClaimConcurrencyTests(TransactionTestCase):
    reset_sequences = True

    def test_concurrent_cross_flow_reuse_creates_one_claim(self):
        barrier = threading.Barrier(2, timeout=10)
        outcomes = []
        lock = threading.Lock()

        def worker(target, source):
            close_old_connections()
            try:
                barrier.wait()
                claim_outbound_transaction(
                    reference="REFUND-RACE-001",
                    source=source,
                    target=target,
                )
                result = "ok"
            except ValidationError:
                result = "blocked"
            finally:
                close_old_connections()
            with lock:
                outcomes.append(result)

        threads = [
            threading.Thread(target=worker, args=("invoice_excess:1", "hoan_du_hoa_don")),
            threading.Thread(target=worker, args=("checkout_deposit:1", "hoan_coc_tra_phong")),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=15)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual(sorted(outcomes), ["blocked", "ok"])
        self.assertEqual(ClaimGiaoDichNganHang.objects.count(), 1)

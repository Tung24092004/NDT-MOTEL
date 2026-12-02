"""Fail-closed OCR facts for payment evidence.

OCR output is a proposal for reconciliation. It is never proof that money
reached the motel's bank account.
"""
from dataclasses import dataclass
from io import BytesIO
import logging
import re
import threading
import unicodedata
import warnings

from django.conf import settings
from PIL import Image, UnidentifiedImageError

logger = logging.getLogger(__name__)
MAX_OCR_BYTES = 5 * 1024 * 1024
MAX_OCR_PIXELS = 25_000_000
DEFAULT_OCR_TIMEOUT_SECONDS = 15
ALLOWED_OCR_FORMATS = {"JPEG", "PNG", "WEBP"}
_TESSERACT_LOCK = threading.Lock()


@dataclass(frozen=True)
class ReceiptFacts:
    amount: int | None
    payment_reference: str | None
    transaction_reference: str | None
    completed: bool = False
    status: str = "unknown"


def _normalized_text(text):
    text = unicodedata.normalize("NFD", (text or "").upper())
    text = "".join(char for char in text if not unicodedata.combining(char))
    return text.replace("Đ", "D")


def normalize_payment_reference(value):
    return re.sub(r"[^A-Z0-9]", "", _normalized_text(value or ""))


def matches_expected_payment_reference(value, expected):
    """Allow only one directional OCR glyph error in a generated digit."""
    actual_key = normalize_payment_reference(value)
    expected_key = normalize_payment_reference(expected)
    if not actual_key or not expected_key or len(actual_key) != len(expected_key):
        return False
    if actual_key == expected_key:
        return True
    allowed = {"0": {"O"}, "1": {"I", "L"}}
    differences = [
        (actual, wanted)
        for actual, wanted in zip(actual_key, expected_key)
        if actual != wanted
    ]
    return len(differences) == 1 and differences[0][0] in allowed.get(
        differences[0][1], set()
    )


_FAILURE_PATTERNS = (
    r"\bKHONG\s+THANH\s+CONG\b",
    r"\bTHAT\s+BAI\b",
    r"\b(?:FAILED|FAILURE|DECLINED|UNSUCCESSFUL)\b",
)
_PROCESSING_PATTERNS = (
    r"\bDANG\s+XU\s+LY\b",
    r"\bCHO\s+XU\s+LY\b",
    r"\b(?:PENDING|PROCESSING|IN\s+PROGRESS)\b",
)
_SUCCESS_PATTERNS = (
    r"\bTHANH\s+C(?:O|0)NG\b",
    r"\bHOAN\s+TAT\b",
    r"\b(?:SUCCESS|SUCCESSFUL|COMPLETED)\b",
)


def _transaction_status(text):
    """Classify explicit receipt status and fail closed on contradictions."""
    failure = any(re.search(pattern, text) for pattern in _FAILURE_PATTERNS)
    processing = any(re.search(pattern, text) for pattern in _PROCESSING_PATTERNS)
    success_text = text
    for pattern in _FAILURE_PATTERNS:
        success_text = re.sub(pattern, " ", success_text)
    success = any(re.search(pattern, success_text) for pattern in _SUCCESS_PATTERNS)
    states = [
        name for name, present in (
            ("success", success), ("failure", failure), ("processing", processing)
        ) if present
    ]
    if len(states) > 1:
        return "conflict"
    return states[0] if states else "unknown"


_NUMBER = r"[-+]?\s*(?:\d{1,3}(?:[.,\s]\d{3})+|\d+)"
_AMOUNT_LABEL = re.compile(
    r"\b(?:SO\s*TIEN(?:\s*(?:GIAO\s*DICH|CHUYEN(?:\s*KHOAN)?|THANH\s*TOAN))?|"
    r"TONG\s*TIEN|AMOUNT|TRANSFER\s*AMOUNT)\b"
)
_EXCLUDED_AMOUNT_LABEL = re.compile(
    r"\b(?:PHI|FEE|SO\s*DU|BALANCE|HAN\s*MUC|LIMIT)\b"
)
_FIELD_BOUNDARY = re.compile(
    r"\b(?:MA\s*GIAO\s*DICH|MA\s*GD|TRANSACTION\s*(?:ID|CODE|REF)|"
    r"NOI\s*DUNG|TIN\s*NHAN|MA\s*THANH\s*TOAN|SO\s*TIEN|AMOUNT|"
    r"PHI|FEE|SO\s*DU|BALANCE|THOI\s*GIAN|NGAY|DATE|TIME)\b"
)


def _parse_integer(raw):
    compact = re.sub(r"[.,\s]", "", raw or "")
    if not re.fullmatch(r"[-+]?\d+", compact):
        return None
    try:
        return int(compact)
    except (TypeError, ValueError):
        return None


def _one_consistent(values):
    present = [value for value in values if value is not None]
    unique = list(dict.fromkeys(present))
    return unique[0] if len(unique) == 1 else None


def _extract_amount(lines, status):
    labelled = []
    excluded_indexes = set()
    for index, line in enumerate(lines):
        if _EXCLUDED_AMOUNT_LABEL.search(line):
            excluded_indexes.update({index, index + 1})
            continue
        label = _AMOUNT_LABEL.search(line)
        if not label:
            continue
        match = re.search(_NUMBER, line[label.end():])
        if (
            not match
            and index + 1 < len(lines)
            and not _FIELD_BOUNDARY.search(lines[index + 1])
        ):
            match = re.search(_NUMBER, lines[index + 1])
        if match:
            labelled.append(_parse_integer(match.group(0)))
    if labelled:
        return _one_consistent(labelled)
    if status != "success":
        return None
    values = []
    for index, line in enumerate(lines):
        if index in excluded_indexes:
            continue
        match = re.fullmatch(rf"\s*({_NUMBER})\s*(?:D|VND)\s*", line)
        if match:
            values.append(_parse_integer(match.group(1)))
    return _one_consistent(values)


def _collect_labelled_values(lines, label_pattern, *, transaction=False):
    values = []
    for index, line in enumerate(lines):
        label = re.search(label_pattern, line)
        if not label:
            continue
        chunks = []
        tail = line[label.end():].lstrip(" :-#")
        if tail:
            chunks.append(tail)
        for following in lines[index + 1:index + 4]:
            if _FIELD_BOUNDARY.search(following):
                break
            if following.strip():
                chunks.append(following.strip())
        raw = " ".join(chunks).strip(' \t"')
        if transaction:
            value = re.sub(r"\s+", "", raw)
            value = value if re.fullmatch(r"[A-Z0-9-]{4,100}", value) else None
        else:
            value = re.sub(r"\s+", " ", raw).strip()
            value = value[:100] if normalize_payment_reference(value) else None
        if value:
            values.append(value)
    normalizer = (lambda value: value) if transaction else normalize_payment_reference
    keys = {normalizer(value) for value in values}
    return values[0] if len(keys) == 1 else None


def _facts_from_text(text):
    normalized = _normalized_text(text)
    lines = [line.strip() for line in normalized.splitlines() if line.strip()]
    status = _transaction_status(normalized)
    payment_reference = _collect_labelled_values(
        lines,
        r"\b(?:NOI\s*DUNG|TIN\s*NHAN|MA\s*THANH\s*TOAN|"
        r"MA\s*(?:DOI\s*CHIEU|THAM\s*CHIEU))\b",
    )
    if payment_reference is None:
        standalone = [
            line.strip(' \t"') for line in lines
            if re.fullmatch(r'["“”]?\s*(?:COC|NDT)[ A-Z0-9.-]{7,99}["“”]?', line)
        ]
        payment_reference = _one_consistent(standalone)
    transaction_reference = _collect_labelled_values(
        lines,
        r"\b(?:MA\s*GIAO\s*DICH|MA\s*GD|TRANSACTION\s*(?:ID|CODE|REF))\b",
        transaction=True,
    )
    return ReceiptFacts(
        amount=_extract_amount(lines, status),
        payment_reference=payment_reference,
        transaction_reference=transaction_reference,
        completed=status == "success",
        status=status,
    )


def _facts_complete(facts):
    return bool(
        facts.status == "success"
        and facts.amount is not None
        and facts.payment_reference
        and facts.transaction_reference
    )


def _merge_facts(primary, supplemental):
    """Combine OCR passes without hiding conflicting values or statuses."""
    def consistent(first, second, *, normalizer=None):
        if first is None:
            return second
        if second is None:
            return first
        left = normalizer(first) if normalizer else first
        right = normalizer(second) if normalizer else second
        return first if left == right else None

    statuses = {
        value for value in (primary.status, supplemental.status)
        if value != "unknown"
    }
    status = (
        statuses.pop() if len(statuses) == 1
        else ("unknown" if not statuses else "conflict")
    )
    return ReceiptFacts(
        amount=consistent(primary.amount, supplemental.amount),
        payment_reference=consistent(
            primary.payment_reference, supplemental.payment_reference,
            normalizer=normalize_payment_reference,
        ),
        transaction_reference=consistent(
            primary.transaction_reference, supplemental.transaction_reference,
        ),
        completed=status == "success",
        status=status,
    )


def _read_limited(uploaded):
    payload = uploaded.read(MAX_OCR_BYTES + 1)
    try:
        uploaded.seek(0)
    except (AttributeError, OSError):
        pass
    return payload if len(payload) <= MAX_OCR_BYTES else None


def read_receipt(uploaded):
    """Read bounded image data and return proposed facts, or None safely."""
    try:
        import pytesseract
        command = getattr(
            settings, "PAYMENT_OCR_TESSERACT_CMD",
            getattr(settings, "PAYMENT_DEMO_TESSERACT_CMD", ""),
        )
        if not command:
            return None
        payload = _read_limited(uploaded)
        if payload is None:
            logger.warning("Payment OCR rejected an over-size image")
            return None
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(payload)) as image:
                if image.format not in ALLOWED_OCR_FORMATS:
                    return None
                if image.width * image.height > MAX_OCR_PIXELS:
                    logger.warning("Payment OCR rejected an over-pixel image")
                    return None
                rgb = image.convert("RGB")
                timeout = int(getattr(
                    settings, "PAYMENT_OCR_TIMEOUT_SECONDS",
                    DEFAULT_OCR_TIMEOUT_SECONDS,
                ))
                timeout = min(max(timeout, 1), 60)
                with _TESSERACT_LOCK:
                    pytesseract.pytesseract.tesseract_cmd = command
                    text = pytesseract.image_to_string(
                        rgb, config="--psm 6", timeout=timeout,
                    )
                    facts = _facts_from_text(text)
                    if not _facts_complete(facts):
                        supplemental = pytesseract.image_to_string(
                            rgb, config="--psm 11", timeout=timeout,
                        )
                        facts = _merge_facts(
                            facts, _facts_from_text(supplemental),
                        )
                return facts
    except (
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        UnidentifiedImageError,
        OSError,
        TypeError,
        ValueError,
    ) as exc:
        logger.warning("Payment OCR rejected image input: %s", type(exc).__name__)
    except Exception as exc:
        logger.warning("Payment OCR unavailable: %s", type(exc).__name__)
    return None

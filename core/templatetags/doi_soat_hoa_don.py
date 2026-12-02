from django import template
from core.dich_vu.doi_soat_hoa_don_ocr import prepare_review
register = template.Library()

@register.simple_tag(takes_context=True)
def invoice_ocr_review(context, invoice):
    request = context.get("request")
    return prepare_review(invoice, getattr(request, "user", None))

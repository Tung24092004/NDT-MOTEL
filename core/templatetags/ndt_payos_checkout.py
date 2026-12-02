from django import template
from django.conf import settings

register = template.Library()


@register.simple_tag
def ndt_payos_enabled():
    return settings.PAYOS_ENABLED

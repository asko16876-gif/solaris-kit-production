"""
Template tags and filters shared by all apps (owner: Architect).

Load in a template with ``{% load solaris_tags %}``.

* ``{% url_replace page=3 %}``  - current query string with ``page`` replaced
* ``{{ amount|money }}``        - 1 234 567,50 <currency label from settings>
* ``{{ price|usd }}``           - $1 234,50 (raw material purchases are in US dollars)
* ``{{ quantity|qty }}``        - 12,5 (no trailing zeros)
* ``{{ mapping|get_item:key }}``- dictionary lookup
"""
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django import template
from django.conf import settings

register = template.Library()

NBSP = " "


@register.simple_tag(takes_context=True)
def url_replace(context, **kwargs):
    """
    Return the current query string with some parameters replaced.

    Used by pagination so that search and filter parameters are preserved::

        <a href="?{% url_replace page=3 %}">3</a>
    """
    query = context["request"].GET.copy()
    for key, value in kwargs.items():
        query[key] = value
    return query.urlencode()


@register.filter
def get_item(mapping, key):
    """Dictionary lookup in templates: ``{{ my_dict|get_item:key }}``."""
    try:
        return mapping.get(key)
    except AttributeError:
        return None


def _to_decimal(value):
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


@register.filter
def money(value):
    """Format a Decimal amount with thousands separators and the project currency label."""
    if value is None or value == "":
        return "—"
    try:
        amount = _to_decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        return value
    sign = "-" if amount < 0 else ""
    integer_part, fraction = f"{abs(amount):.2f}".split(".")
    grouped = f"{int(integer_part):,}".replace(",", NBSP)
    label = getattr(settings, "CURRENCY_LABEL", "")
    text = f"{sign}{grouped},{fraction}"
    return f"{text}{NBSP}{label}" if label else text


@register.filter
def qty(value):
    """Format a quantity without useless trailing zeros: 12.500 -> 12,5 ; 3.000 -> 3."""
    if value is None or value == "":
        return "—"
    try:
        number = _to_decimal(value)
    except (InvalidOperation, ValueError):
        return value
    text = format(number.normalize(), "f")
    if "." in text:
        integer_part, fraction = text.split(".")
    else:
        integer_part, fraction = text, ""
    sign = "-" if integer_part.startswith("-") else ""
    grouped = f"{int(integer_part.lstrip('-')):,}".replace(",", NBSP)
    return f"{sign}{grouped},{fraction}" if fraction else f"{sign}{grouped}"


@register.filter
def usd(value, places=2):
    """Format an amount in US dollars: 1234.5 -> $1 234,50 ; ``|usd:4`` shows 4 decimal places."""
    if value is None or value == "":
        return "—"
    try:
        places = int(places)
        amount = _to_decimal(value).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, TypeError):
        return value
    sign = "-" if amount < 0 else ""
    integer_part, _, fraction = f"{abs(amount):.{places}f}".partition(".")
    grouped = f"{int(integer_part):,}".replace(",", NBSP)
    return f"{sign}${grouped},{fraction}" if fraction else f"{sign}${grouped}"

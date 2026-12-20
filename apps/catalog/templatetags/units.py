from decimal import Decimal

from django import template

register = template.Library()


@register.filter
def units(value):
    return Decimal(value) / 100


@register.filter
def magnitude(value):
    return abs(value)

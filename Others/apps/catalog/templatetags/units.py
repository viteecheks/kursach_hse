from decimal import Decimal

from django import template

register = template.Library()


@register.filter
def units(value):
    return Decimal(value) / 100


@register.filter
def magnitude(value):
    return abs(value)


@register.filter
def duration(days):
    if 11 <= days % 100 <= 14:
        unit = "дней"
    elif days % 10 == 1:
        unit = "день"
    elif days % 10 in (2, 3, 4):
        unit = "дня"
    else:
        unit = "дней"
    return f"{days} {unit}"

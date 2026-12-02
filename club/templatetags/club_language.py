from django import template
from django.utils.translation import get_language

from config.locales import DEFAULT_LOCALE, LOCALES, RTL_LOCALES, match_locale

register = template.Library()


@register.simple_tag
def language_options():
    return LOCALES


@register.simple_tag
def active_locale():
    return match_locale(get_language() or '') or DEFAULT_LOCALE


@register.filter
def text_direction(tag):
    return 'rtl' if tag in RTL_LOCALES else 'ltr'

from django.conf import settings
from django.http import HttpResponseBadRequest, HttpResponseRedirect
from django.utils import translation
from django.utils.cache import patch_vary_headers
from django.utils.deprecation import MiddlewareMixin
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation.trans_real import parse_accept_lang_header
from django.views.decorators.http import require_POST

from config.locales import CANONICAL, DEFAULT_LOCALE, catalog_language, match_locale


def explicit_preference(code):
    # The first versions of the app stored these two short tags.
    if code in ('en', 'de'):
        return match_locale(code)
    return CANONICAL.get(code.lower()) if code else None


class LanguageMiddleware(MiddlewareMixin):
    def process_request(self, request):
        preference = explicit_preference(request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME))
        request.language_preference = preference or 'auto'
        locale = preference
        if not locale:
            for tag, quality in parse_accept_lang_header(request.headers.get('Accept-Language', '')):
                if quality > 0 and (locale := match_locale(tag)):
                    break
        request.LANGUAGE_CODE = locale or DEFAULT_LOCALE
        translation.activate(catalog_language(request.LANGUAGE_CODE))

    def process_response(self, request, response):
        patch_vary_headers(response, ('Accept-Language', 'Cookie'))
        response.headers.setdefault('Content-Language', request.LANGUAGE_CODE)
        return response


@require_POST
def change_language(request):
    code = request.POST.get('language')
    preference = explicit_preference(code)
    if not preference and code != 'auto':
        return HttpResponseBadRequest()

    for candidate in (request.POST.get('next'), request.headers.get('Referer'), '/'):
        if url_has_allowed_host_and_scheme(candidate, {request.get_host()}, require_https=request.is_secure()):
            break
    response = HttpResponseRedirect(candidate)
    if preference:
        response.set_cookie(
            settings.LANGUAGE_COOKIE_NAME, preference,
            max_age=settings.LANGUAGE_COOKIE_AGE, path=settings.LANGUAGE_COOKIE_PATH,
            domain=settings.LANGUAGE_COOKIE_DOMAIN, secure=settings.LANGUAGE_COOKIE_SECURE,
            httponly=settings.LANGUAGE_COOKIE_HTTPONLY, samesite=settings.LANGUAGE_COOKIE_SAMESITE,
        )
    else:
        response.delete_cookie(settings.LANGUAGE_COOKIE_NAME, path=settings.LANGUAGE_COOKIE_PATH,
                               domain=settings.LANGUAGE_COOKIE_DOMAIN, samesite=settings.LANGUAGE_COOKIE_SAMESITE)
    return response

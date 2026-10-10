from django.http import HttpResponse
from django.template.loader import get_template
from django.utils.translation import gettext


def error_response(request, status):
    titles = {403: gettext('Zugriff nicht möglich'), 404: gettext('Seite nicht gefunden'), 500: gettext('Vorübergehend nicht verfügbar')}
    # No request context processors: the error page works when the database is down.
    html = get_template('errors/error.html').render({'status': status, 'title': titles[status],
        'request_id': getattr(request, 'request_id', ''), 'retry': status == 500})
    response = HttpResponse(html, status=status)
    response['Cache-Control'] = 'no-store, private'
    response['X-Content-Type-Options'] = 'nosniff'
    response['Content-Security-Policy'] = "default-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
    return response


def server_error(request): return error_response(request, 500)
def not_found(request, exception): return error_response(request, 404)
def forbidden(request, exception): return error_response(request, 403)
def csrf_failure(request, reason=''): return error_response(request, 403)

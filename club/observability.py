"""Operational events deliberately omit request data and exception messages."""
import json
import logging
import uuid
from datetime import datetime, timezone

logger = logging.getLogger('openclubmanager.requests')


class OperationalFormatter(logging.Formatter):
    def format(self, record):
        return json.dumps({'time': datetime.now(timezone.utc).isoformat(), 'event': 'http_error',
            'status': record.status, 'request_id': record.request_id,
            'method': record.method, 'route': record.route}, ensure_ascii=True)


class RequestLogMiddleware:
    def __init__(self, get_response): self.get_response = get_response

    def __call__(self, request):
        request.request_id = uuid.uuid4().hex
        response = self.get_response(request)
        response['X-Request-ID'] = request.request_id
        if response.status_code >= 500 or response.status_code in (400, 403, 429):
            match = getattr(request, 'resolver_match', None)
            logger.warning('http_error', extra={'status': response.status_code, 'request_id': request.request_id,
                'method': request.method if request.method in ('GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS') else 'OTHER',
                'route': getattr(match, 'route', None) or 'unmatched'})
        return response

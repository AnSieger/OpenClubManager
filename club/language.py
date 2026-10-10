from django.conf import settings
from django.http import HttpResponseBadRequest
from django.views.decorators.http import require_POST
from django.views.i18n import set_language


@require_POST
def change_language(request):
    # Django's endpoint also accepts languages outside settings.LANGUAGES.
    # Limit preferences to the two complete application translations.
    if request.POST.get('language') not in dict(settings.LANGUAGES):
        return HttpResponseBadRequest()
    return set_language(request)

"""Language selection for the standalone installer, before Django is available."""
import gettext
import os
from functools import lru_cache
from pathlib import Path

from .locales import DEFAULT_LOCALE, catalog_language, match_locale

DOMAIN = 'ocm'
LOCALES = Path(__file__).resolve().parents[1] / 'locale'


def system_locale():
    preferences = os.environ.get('LANGUAGE', '').split(':')
    preferences.append(next((os.environ[key] for key in ('LC_ALL', 'LC_MESSAGES', 'LANG') if os.environ.get(key)), ''))
    for value in preferences:
        language = value.split('.', 1)[0].split('@', 1)[0].replace('_', '-')
        if language and (tag := match_locale(language)):
            return tag
    return DEFAULT_LOCALE


@lru_cache(maxsize=50)
def catalogue(tag):
    language = catalog_language(tag)
    candidates = [language.replace('-', '_'), language.split('-')[0]]
    # Avoid gettext's OS-dependent locale aliases. Keep script catalogs distinct.
    parts = language.split('-')
    if len(parts) == 2:
        suffix = parts[1].title() if len(parts[1]) == 4 else parts[1].upper()
        candidates.insert(0, parts[0] + '_' + suffix)
    for code in dict.fromkeys(candidates):
        path = LOCALES / code / 'LC_MESSAGES' / (DOMAIN + '.mo')
        if path.is_file():
            with path.open('rb') as stream:
                return gettext.GNUTranslations(stream)
    return gettext.NullTranslations()


def _(message):
    return catalogue(system_locale()).gettext(message)


def configure_argparse():
    # argparse reads gettext hooks from its module namespace, even for nested parsers.
    import argparse
    translations = catalogue(system_locale())
    argparse._ = translations.gettext
    argparse.ngettext = translations.ngettext

"""Public BCP 47 tags and their names in the language picker."""

LOCALES = (
    ('en-US', 'English (US)'),
    ('de-DE', 'Deutsch (Deutschland)'),
    ('es-ES', 'Español (España)'),
    ('es-419', 'Español (Latinoamérica)'),
    ('fr-FR', 'Français (France)'),
    ('fr-CA', 'Français (Canada)'),
    ('pt-PT', 'Português (Portugal)'),
    ('pt-BR', 'Português (Brasil)'),
    ('zh-Hans-CN', '简体中文（中国）'),
    ('zh-Hant-TW', '繁體中文（台灣）'),
    ('ar-001', 'العربية'),
    ('hi-IN', 'हिन्दी'),
    ('bn-BD', 'বাংলা'),
    ('ru-RU', 'Русский'),
    ('ja-JP', '日本語'),
    ('ko-KR', '한국어'),
    ('id-ID', 'Bahasa Indonesia'),
    ('ur-PK', 'اردو'),
    ('tr-TR', 'Türkçe'),
    ('vi-VN', 'Tiếng Việt'),
    ('it-IT', 'Italiano'),
    ('uk-UA', 'Українська'),
    ('pl-PL', 'Polski'),
    ('nl-NL', 'Nederlands'),
    ('th-TH', 'ไทย'),
    ('fa-IR', 'فارسی'),
    ('pa-Guru-IN', 'ਪੰਜਾਬੀ (ਗੁਰਮੁਖੀ)'),
    ('pa-Arab-PK', 'پنجابی (شاہ مکھی)'),
    ('ta-IN', 'தமிழ்'),
    ('te-IN', 'తెలుగు'),
    ('mr-IN', 'मराठी'),
    ('gu-IN', 'ગુજરાતી'),
    ('kn-IN', 'ಕನ್ನಡ'),
    ('ml-IN', 'മലയാളം'),
    ('fil-PH', 'Filipino'),
    ('ms-MY', 'Bahasa Melayu'),
    ('sw-TZ', 'Kiswahili'),
    ('ro-RO', 'Română'),
    ('el-GR', 'Ελληνικά'),
    ('cs-CZ', 'Čeština'),
    ('sv-SE', 'Svenska'),
    ('da-DK', 'Dansk'),
    ('nb-NO', 'Norsk bokmål'),
    ('fi-FI', 'Suomi'),
    ('he-IL', 'עברית'),
    ('hu-HU', 'Magyar'),
    ('bg-BG', 'Български'),
    ('my-MM', 'မြန်မာ'),
    ('ha-NG', 'Hausa'),
    ('am-ET', 'አማርኛ'),
)

DEFAULT_LOCALE = 'de-DE'
RTL_LOCALES = frozenset({'ar-001', 'fa-IR', 'he-IL', 'pa-Arab-PK', 'ur-PK'})
CANONICAL = {tag.lower(): tag for tag, _ in LOCALES}
DEFAULT_FOR_LANGUAGE = {}
for tag, _ in LOCALES:
    DEFAULT_FOR_LANGUAGE.setdefault(tag.split('-')[0], tag)


def catalog_language(tag):
    # Django/gettext looks up script catalogs as zh_Hans and pa_Arab.
    parts = tag.lower().split('-')
    return '-'.join(parts[:2]) if len(parts) == 3 else tag.lower()


LATIN_AMERICAN_SPANISH = frozenset(
    '419 ar bo br bz cl co cr cu do ec gt hn mx ni pa pe pr py sv us uy ve'.split()
)
LANGUAGE_ALIASES = {'in': 'id', 'iw': 'he', 'no': 'nb', 'tl': 'fil', 'pnb': 'pa-arab'}


def match_locale(language):
    """Match a browser tag, preserving regional and script distinctions."""
    code = language.lower()
    if code in CANONICAL:
        return CANONICAL[code]
    base, *subtags = code.split('-')
    # Ignore Unicode extensions and private-use subtags for region selection.
    for index, subtag in enumerate(subtags):
        if len(subtag) == 1:
            subtags = subtags[:index]
            break
    base = LANGUAGE_ALIASES.get(base, base)
    if base == 'pa-arab':
        return 'pa-Arab-PK'
    if base == 'zh':
        if 'hans' in subtags:
            return 'zh-Hans-CN'
        if 'hant' in subtags or {'tw', 'hk', 'mo'}.intersection(subtags):
            return 'zh-Hant-TW'
    if base == 'pa':
        if 'guru' in subtags:
            return 'pa-Guru-IN'
        if 'arab' in subtags or 'pk' in subtags:
            return 'pa-Arab-PK'
    if base == 'es' and LATIN_AMERICAN_SPANISH.intersection(subtags):
        return 'es-419'
    if base == 'pt' and 'br' in subtags:
        return 'pt-BR'
    if base == 'fr' and 'ca' in subtags:
        return 'fr-CA'
    return DEFAULT_FOR_LANGUAGE.get(base)

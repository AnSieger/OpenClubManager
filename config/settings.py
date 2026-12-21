import os
from pathlib import Path
from django.core.exceptions import ImproperlyConfigured
from .locales import DEFAULT_LOCALE, LOCALES, catalog_language

BASE_DIR = Path(__file__).resolve().parent.parent
DEBUG = os.environ.get('DJANGO_DEBUG', '0') == '1'
SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', '')
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = 'development-only-never-use-in-production-openclubmanager'
    else:
        raise ImproperlyConfigured('DJANGO_SECRET_KEY must be set (at least 50 random characters).')
if not DEBUG and len(SECRET_KEY) < 50:
    raise ImproperlyConfigured('DJANGO_SECRET_KEY must have at least 50 characters.')
ALLOWED_HOSTS = os.environ.get('DJANGO_ALLOWED_HOSTS', 'localhost,127.0.0.1' if DEBUG else '').split(',')
if not DEBUG and (not any(ALLOWED_HOSTS) or '*' in ALLOWED_HOSTS):
    raise ImproperlyConfigured('Set explicit DJANGO_ALLOWED_HOSTS.')
INSTALLED_APPS = ['django.contrib.auth', 'django.contrib.contenttypes', 'django.contrib.sessions', 'django.contrib.messages', 'django.contrib.staticfiles', 'club', 'django_countries']
MIDDLEWARE = ['club.observability.RequestLogMiddleware', 'django.middleware.security.SecurityMiddleware', 'whitenoise.middleware.WhiteNoiseMiddleware', 'django.contrib.sessions.middleware.SessionMiddleware', 'club.language.LanguageMiddleware', 'django.middleware.common.CommonMiddleware', 'django.middleware.csrf.CsrfViewMiddleware', 'django.contrib.auth.middleware.AuthenticationMiddleware', 'club.middleware.SecurityMiddleware', 'django.contrib.messages.middleware.MessageMiddleware', 'django.middleware.clickjacking.XFrameOptionsMiddleware']
ROOT_URLCONF = 'config.urls'
TEMPLATES = [{'BACKEND': 'django.template.backends.django.DjangoTemplates', 'DIRS': [BASE_DIR / 'templates'], 'APP_DIRS': True, 'OPTIONS': {'context_processors': ['django.template.context_processors.request', 'django.contrib.auth.context_processors.auth', 'django.contrib.messages.context_processors.messages', 'club.context.navigation']}}]
WSGI_APPLICATION = 'config.wsgi.application'
if os.environ.get('POSTGRES_HOST'):
    DATABASES = {'default': {'ENGINE': 'django.db.backends.postgresql', 'HOST': os.environ['POSTGRES_HOST'], 'NAME': os.environ.get('POSTGRES_DB', 'openclubmanager'), 'USER': os.environ.get('POSTGRES_USER', 'openclubmanager'), 'PASSWORD': os.environ['POSTGRES_PASSWORD'], 'CONN_MAX_AGE': 60}}
else:
    if not DEBUG:
        raise ImproperlyConfigured('Production requires PostgreSQL: set POSTGRES_HOST and credentials.')
    DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': BASE_DIR / 'db.sqlite3'}}
PASSWORD_HASHERS = ['django.contrib.auth.hashers.Argon2PasswordHasher', 'django.contrib.auth.hashers.PBKDF2PasswordHasher']
AUTH_PASSWORD_VALIDATORS = [{'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'}, {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 12}}, {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'}, {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'}]
AUTHENTICATION_BACKENDS = ['club.auth.EmailBackend']
LANGUAGE_CODE = catalog_language(DEFAULT_LOCALE)
LANGUAGES = [(catalog_language(tag), label) for tag, label in LOCALES]
# Keep supplemental Django validation/date translations separate from extracted app text.
LOCALE_PATHS = [BASE_DIR / 'locale', BASE_DIR / 'config' / 'framework_locale']
FORMAT_MODULE_PATH = 'config.formats'
LANGUAGE_COOKIE_AGE = 365 * 24 * 3600
LANGUAGE_COOKIE_HTTPONLY = True
LANGUAGE_COOKIE_SAMESITE = 'Lax'
LANGUAGE_COOKIE_SECURE = not DEBUG
TIME_ZONE = 'Europe/Berlin'
USE_I18N = True
USE_TZ = True
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_DIRS = [BASE_DIR / 'static']
STORAGES = {'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'}, 'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'}}
LOGIN_URL = '/anmelden/'
LOGIN_REDIRECT_URL = '/'
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = 'Lax'
SESSION_COOKIE_AGE = 8 * 3600
SESSION_SAVE_EVERY_REQUEST = False
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SECURE_SSL_REDIRECT = not DEBUG
SECURE_REDIRECT_EXEMPT = [r'^healthz/$']
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_HSTS_SECONDS = 31536000 if not DEBUG else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = False
SECURE_REFERRER_POLICY = 'same-origin'
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_CROSS_ORIGIN_OPENER_POLICY = 'same-origin'
X_FRAME_OPTIONS = 'DENY'
# Trust forwarded HTTPS only when the app is exclusively behind the included proxy.
if os.environ.get('TRUST_PROXY', '0') == '1':
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
CSRF_TRUSTED_ORIGINS = [x for x in os.environ.get('CSRF_TRUSTED_ORIGINS', '').split(',') if x]
DATA_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024
# A 10,000-row bank import can require one explicit decision per duplicate.
# The request body limit remains unchanged.
DATA_UPLOAD_MAX_NUMBER_FIELDS = 11000
FILE_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024
EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
EMAIL_HOST = os.environ.get('EMAIL_HOST', 'localhost')
EMAIL_PORT = int(os.environ.get('EMAIL_PORT', '587'))
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '')
EMAIL_USE_TLS = os.environ.get('EMAIL_USE_TLS', '1') == '1'
EMAIL_USE_SSL = os.environ.get('EMAIL_USE_SSL', '0') == '1'
EMAIL_TIMEOUT = int(os.environ.get('EMAIL_TIMEOUT', '15'))
if EMAIL_USE_TLS and EMAIL_USE_SSL:
    raise ImproperlyConfigured('Configure either SMTP STARTTLS or SMTP SSL, not both.')
DEFAULT_FROM_EMAIL = os.environ.get('DEFAULT_FROM_EMAIL', 'OpenClubManager <noreply@localhost>')
PASSWORD_RESET_TIMEOUT = 3600
REQUIRE_PRIVILEGED_MFA = os.environ.get('REQUIRE_PRIVILEGED_MFA', '1' if not DEBUG else '0') == '1'

if not DEBUG and not REQUIRE_PRIVILEGED_MFA:
    raise ImproperlyConfigured('Privileged MFA must remain enabled in production.')
CSRF_FAILURE_VIEW = 'club.errors.csrf_failure'
# Status, method, route pattern and generated request ID only; no body, query or identity.
LOGGING = {
    'version': 1, 'disable_existing_loggers': False,
    'formatters': {'operational': {'()': 'club.observability.OperationalFormatter'}},
    'handlers': {'operational': {'class': 'logging.StreamHandler', 'formatter': 'operational'}, 'discard': {'class': 'logging.NullHandler'}},
    'loggers': {
        'openclubmanager.requests': {'handlers': ['operational'], 'level': 'WARNING', 'propagate': False},
        'django.request': {'handlers': ['discard'], 'propagate': False},
        'django.security': {'handlers': ['discard'], 'propagate': False},
    },
}

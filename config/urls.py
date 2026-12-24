from django.urls import path
from club.language import change_language
from django.contrib.auth import views as auth_views
from club import views
from club import finance_views
from club import bank_views
from club import passkey_views
from club.installation import installation

urlpatterns = [
    path('einrichten/', installation, name='installation'),
    path('sprache/', change_language, name='set_language'),
    path('', views.dashboard, name='dashboard'),
    path('healthz/', views.health, name='health'),
    path('anmelden/', views.signin, name='login'),
    path('anmelden/code/', views.signin_otp, name='login_otp'),
    path('anmelden/passkey/start/', passkey_views.passkey_login_begin, name='passkey_login_begin'),
    path('anmelden/passkey/bestaetigen/', passkey_views.passkey_login_finish, name='passkey_login_finish'),
    path('abmelden/', views.signout, name='logout'),
    path('beitreten/', views.signup, name='signup'),
    path('passwort/', views.password_reset, name='password_reset'),
    path('passwort/gesendet/', auth_views.PasswordResetDoneView.as_view(template_name='auth/reset_done.html'), name='password_reset_done'),
    path('passwort/neu/<uidb64>/<token>/', auth_views.PasswordResetConfirmView.as_view(template_name='auth/reset_confirm.html'), name='password_reset_confirm'),
    path('passwort/erledigt/', auth_views.PasswordResetCompleteView.as_view(template_name='auth/reset_complete.html'), name='password_reset_complete'),
    path('konto/', views.account, name='account'),
    path('konto/qr/', views.mfa_qr, name='mfa_qr'),
    path('konto/passkeys/start/', passkey_views.passkey_register_begin, name='passkey_register_begin'),
    path('konto/passkeys/bestaetigen/', passkey_views.passkey_register_finish, name='passkey_register_finish'),
    path('konto/passkeys/<int:pk>/entfernen/', passkey_views.passkey_remove, name='passkey_remove'),
    path('verein-wechseln/', views.clubs, name='clubs'),
    path('verein-wechseln/<uuid:pk>/logo/', views.club_logo, name='club_logo'),
    path('einstellungen/', views.settings_view, name='settings'),
    path('einstellungen/logo/', views.logo_update, name='logo_update'),
    path('einladungen/<uuid:pk>/widerrufen/', views.revoke_invite, name='revoke_invite'),
    path('zugang/<int:pk>/rolle/', views.access_role, name='access_role'),
    path('zugang/<int:pk>/beenden/', views.revoke_access, name='revoke_access'),
    path('mein-mitglied/<uuid:pk>/', views.member_profile, name='member_profile'),
    path('termine/<uuid:pk>/rueckmeldung/', views.rsvp, name='rsvp'),
    path('aufgaben/<uuid:pk>/status/', views.task_status, name='task_status'),
    path('mitglieder/import/', views.import_members, name='import_members'),
    path('mitglieder/vorlage/', views.import_template, name='import_template'),
    path('geburtstage/', views.birthdays, name='birthdays'),
    path('beitraege/vorlage/', finance_views.finance_settings, name='finance_settings'),
    path('bank/', bank_views.bank_home, name='bank_home'),
    path('bank/konto/neu/', bank_views.bank_account_create, name='bank_account_create'),
    path('bank/kategorien/', bank_views.bank_categories, name='bank_categories'),
    path('bank/kategorien/<uuid:pk>/', bank_views.bank_categories, name='bank_category_edit'),
    path('bank/konto/<uuid:pk>/zuordnen/', bank_views.bank_quick_allocate, name='bank_quick_allocate'),
    path('bank/konto/<uuid:pk>/', bank_views.bank_account, name='bank_account'),
    path('bank/konto/<uuid:pk>/import/', bank_views.bank_upload, name='bank_upload'),
    path('bank/konto/<uuid:pk>/jahr/<int:year>/', bank_views.bank_year, name='bank_year'),
    path('bank/import/<uuid:pk>/', bank_views.bank_import, name='bank_import'),
    path('bank/import/<uuid:pk>/original/', bank_views.bank_source_download, name='bank_source_download'),
    path('bank/buchung/<uuid:pk>/', bank_views.bank_transaction, name='bank_transaction'),
    path('bank/regel/<uuid:pk>/umschalten/', bank_views.bank_rule_toggle, name='bank_rule_toggle'),
    path('beitraege/mandate/', finance_views.mandates, name='mandates'),
    path('beitraege/mandate/neu/', finance_views.mandate_edit, name='mandate_create'),
    path('beitraege/mandate/<uuid:pk>/', finance_views.mandate_edit, name='mandate_edit'),
    path('beitraege/rechnung/', finance_views.invoice_generate, name='invoice_generate'),
    path('beitraege/e-mail/', finance_views.invoice_email, name='invoice_email'),
    path('beitraege/e-mail/<uuid:pk>/erneut/', finance_views.invoice_email_retry, name='invoice_email_retry'),
    path('beitraege/sepa/', finance_views.sepa_generate, name='sepa_generate'),
    path('beitraege/archiv/', finance_views.invoice_archive, name='invoice_archive'),
    path('beitraege/schreiben/<uuid:pk>/', finance_views.invoice_download, name='invoice_download'),
    path('beitraege/exportdatei/<uuid:pk>/', finance_views.batch_download, name='batch_download'),
    path('beitraege/exportdatei/<uuid:pk>/verwerfen/', finance_views.batch_cancel, name='batch_cancel'),
    path('vermietung/<uuid:pk>/dokumente/<str:kind>/', views.rental_document, name='rental_document'),
    path('vermietung/<uuid:pk>/abschliessen/', views.rental_settle, name='rental_settle'),
    path('<str:key>/export/<str:format>/', views.export, name='export'),
    path('<str:key>/neu/', views.edit, name='create'),
    path('<str:key>/<uuid:pk>/bearbeiten/', views.edit, name='edit'),
    path('<str:key>/<uuid:pk>/loeschen/', views.delete, name='delete'),
    path('<str:key>/<uuid:pk>/', views.detail, name='detail'),
    path('<str:key>/', views.listing, name='listing'),
]

handler500 = 'club.errors.server_error'
handler404 = 'club.errors.not_found'
handler403 = 'club.errors.forbidden'

from django.conf import settings


def mails_in_console(request):
    """True, когда письма выводятся в журнал контейнера вместо SMTP."""
    return {
        "mails_in_console": (
            settings.EMAIL_BACKEND == "django.core.mail.backends.console.EmailBackend"
        ),
        "demo_mailbox_url": settings.DEMO_MAILBOX_URL,
        "email_code_minutes": settings.ACCOUNT_EMAIL_VERIFICATION_BY_CODE_TIMEOUT // 60,
        "reset_code_minutes": settings.ACCOUNT_PASSWORD_RESET_BY_CODE_TIMEOUT // 60,
    }

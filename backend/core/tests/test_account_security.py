import re
import time

import pytest
from allauth.account.models import EmailAddress
from allauth.mfa import app_settings as mfa_settings
from allauth.mfa.models import Authenticator
from allauth.mfa.totp.internal import auth as totp
from django.core import mail
from django.test import Client
from django.urls import reverse

from core.models import User

pytestmark = pytest.mark.django_db

PASSWORD = "Example-text-2026-QA"


@pytest.fixture
def account():
    user = User.objects.create_user(username="security_qa", email="security@example.test", password=PASSWORD)
    EmailAddress.objects.create(user=user, email=user.email, verified=True, primary=True)
    return user


@pytest.mark.parametrize(
    ("route", "heading"),
    [
        ("account_email", "Электронная почта"),
        ("account_change_password", "Пароль"),
        ("mfa_index", "Двухфакторная защита"),
        ("usersessions_list", "Активные сеансы"),
    ],
)
def test_security_pages_require_sign_in_and_render_with_shared_navigation(client, account, route, heading):
    url = reverse(route)
    assert client.get(url).status_code == 302
    client.force_login(account)
    response = client.get(url)
    assert response.status_code == 200
    html = response.content.decode()
    assert f"<h1>{heading}</h1>" in html
    assert f'href="{url}" aria-current="page"' in html
    assert 'href="/account"' in html


def test_end_other_sessions_preserves_current_session(client, account):
    other_browser = Client(HTTP_USER_AGENT="Other test browser")
    client.force_login(account)
    other_browser.force_login(account)
    url = reverse("usersessions_list")
    assert other_browser.get(url).status_code == 200
    response = client.get(url)
    assert response.status_code == 200
    assert "Этот сеанс" in response.content.decode()
    assert "Другой сеанс" in response.content.decode()
    assert "Завершить остальные сеансы" in response.content.decode()

    response = client.post(url, follow=True)
    assert response.status_code == 200
    assert "Других активных сеансов нет." in response.content.decode()
    assert other_browser.get(url).status_code == 302


def test_email_add_and_confirm_code(client, account, settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    client.force_login(account)
    url = reverse("account_email")
    alternate = "alternative@example.test"
    response = client.post(url, {"email": alternate, "action_add": ""})
    confirm_url = reverse("account_email_verification_sent")
    assert response.url == confirm_url
    assert not account.emailaddress_set.filter(email=alternate, verified=True).exists()
    assert mail.outbox[-1].to == [alternate]
    code = next(line.strip() for line in mail.outbox[-1].body.splitlines()
                if re.fullmatch(r"[A-Z0-9-]{4,12}", line.strip()))
    assert client.post(confirm_url, {"code": code}).status_code == 302
    assert account.emailaddress_set.get(email=alternate).verified
    assert "Сделать основным" in client.get(url).content.decode()


def test_change_password_validates_old_password_and_saves_new_password(client, account):
    client.force_login(account)
    url = reverse("account_change_password")
    new_password = "Another-example-2026"
    fields = {"password1": new_password, "password2": new_password}
    assert client.post(url, {**fields, "oldpassword": "Wrong-password"}).status_code == 200
    account.refresh_from_db()
    assert account.check_password(PASSWORD)
    assert client.post(url, {**fields, "oldpassword": PASSWORD}).status_code == 302
    account.refresh_from_db()
    assert account.check_password(new_password)
    assert client.get(url).status_code == 200


def test_totp_setup_validates_code_and_shows_recovery_codes(client, account):
    client.force_login(account)
    url = reverse("mfa_activate_totp")
    response = client.get(url)
    assert response.status_code == 302
    assert response.url.startswith(reverse("account_reauthenticate"))
    challenge = client.get(response.url)
    assert challenge.status_code == 200
    assert 'class="account-manage"' in challenge.content.decode()
    assert client.post(response.url, {"password": PASSWORD}).status_code == 302
    response = client.get(url)
    assert response.status_code == 200
    assert "QR-код для приложения-аутентификатора" in response.content.decode()
    secret = client.session[totp.SECRET_SESSION_KEY]
    wrong_code = "!" * mfa_settings.TOTP_DIGITS
    assert client.post(url, {"code": wrong_code}).status_code == 200
    assert not Authenticator.objects.filter(user=account, type=Authenticator.Type.TOTP).exists()

    counter = int(time.time()) // mfa_settings.TOTP_PERIOD
    correct_code = totp.format_hotp_value(totp.hotp_value(secret, counter))
    assert client.post(url, {"code": correct_code}).status_code == 302
    assert Authenticator.objects.filter(user=account, type=Authenticator.Type.TOTP).exists()
    assert client.get(reverse("mfa_view_recovery_codes")).status_code == 200

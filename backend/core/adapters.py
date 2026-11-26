from allauth.account.adapter import DefaultAccountAdapter
from cryptography.fernet import Fernet
from django.conf import settings
import hashlib, base64


class AccountAdapter(DefaultAccountAdapter):
    def is_open_for_signup(self, request):
        return True


# MFA encryption key must remain stable across application restarts and secret rotations.
from allauth.mfa.adapter import DefaultMFAAdapter


class MFAAdapter(DefaultMFAAdapter):
    def _fernet(self):
        key = getattr(settings, "MFA_ENCRYPTION_KEY", "")
        if not key:
            key = base64.urlsafe_b64encode(
                hashlib.sha256(settings.SECRET_KEY.encode()).digest()
            )
        return Fernet(key)

    def encrypt(self, text):
        return self._fernet().encrypt(text.encode()).decode()

    def decrypt(self, text):
        return self._fernet().decrypt(text.encode()).decode()

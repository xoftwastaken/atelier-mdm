from django.urls import path, include
from core import views

urlpatterns = [
    path("accounts/", include("allauth.account.urls")),
    path("accounts/2fa/", include("allauth.mfa.urls")),
    path("accounts/sessions/", include("allauth.usersessions.urls")),
    path("api/", include("core.urls")),
    path("health/", views.health),
]
# No public MEDIA_URL and no Django admin: platform operations require API authorization + MFA.

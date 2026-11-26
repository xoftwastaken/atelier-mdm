class AuthPageNoStore:
    """Страницы входа, подтверждения email и настройки MFA содержат коды,
    секреты и QR. Кэшировать их нельзя (перенесено из AuthFlow v3)."""

    PREFIXES = ("/accounts/",)

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.path.startswith(self.PREFIXES):
            response["Cache-Control"] = "no-store, max-age=0"
        return response

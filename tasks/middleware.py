from django.conf import settings
from django.utils import translation


class UserLanguageMiddleware:
    """Tizimga kirgan xodim uchun profilidagi tilni yoqadi (cookie bo'lmasa)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user and user.is_authenticated and settings.LANGUAGE_COOKIE_NAME not in request.COOKIES:
            profile = getattr(user, "profile", None)
            if profile and profile.language:
                translation.activate(profile.language)
                request.LANGUAGE_CODE = profile.language
        return self.get_response(request)

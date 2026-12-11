from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend

from .models import normalize_phone


class PhoneOrEmailBackend(ModelBackend):
    """Sign in with either a phone number (07.., +254.., 254..) or an email address."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        User = get_user_model()
        if username is None:
            username = kwargs.get(User.USERNAME_FIELD)
        if not username or password is None:
            return None

        identifier = username.strip()
        if '@' in identifier:
            matches = list(User.objects.filter(email__iexact=identifier)[:2])
        else:
            matches = list(User.objects.filter(phone=normalize_phone(identifier))[:2])

        # no match, or an ambiguous email shared by two accounts: refuse
        if len(matches) != 1:
            User().set_password(password)   # keeps timing similar for unknown users
            return None

        user = matches[0]
        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
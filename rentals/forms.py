from django.contrib.auth.forms import AuthenticationForm

from .models import normalize_phone


class PhoneLoginForm(AuthenticationForm):
    error_messages = {
        'invalid_login': 'Incorrect phone number or password.',
        'inactive': 'This account is inactive.',
    }

    def clean_username(self):
        # accept 0712..., +254712..., 712... and match the stored format
        return normalize_phone(self.cleaned_data['username'])
import secrets
from datetime import date

from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.core.exceptions import ValidationError
from django.db import transaction

from .models import Block, Lease, MaintenanceTicket, Unit, User, normalize_phone


class PhoneLoginForm(AuthenticationForm):
    error_messages = {
        'invalid_login': 'Incorrect phone number or password.',
        'inactive': 'This account is inactive.',
    }

    def clean_username(self):
        return normalize_phone(self.cleaned_data['username'])


class BootstrapMixin:
    def _style(self):
        for f in self.fields.values():
            css = 'form-select' if isinstance(f.widget, forms.Select) else 'form-control'
            f.widget.attrs['class'] = css


def generate_temp_password(length=8):
    alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789'
    return ''.join(secrets.choice(alphabet) for _ in range(length))


class UnitForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Unit
        fields = ['block', 'unit_number', 'floor', 'unit_type', 'size_sqm', 'monthly_rent']
        labels = {'size_sqm': 'Size (m²)', 'monthly_rent': 'Monthly rent (KES)'}

    def __init__(self, *args, owner=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['block'].queryset = Block.objects.filter(owner=owner)
        self.fields['block'].empty_label = None
        self.fields['unit_number'].widget.attrs['placeholder'] = 'e.g. A-204'
        self.fields['unit_type'].widget.attrs['placeholder'] = 'e.g. 2 Bedroom Balcony'
        self._style()


class TenantRegistrationForm(BootstrapMixin, forms.Form):
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150, required=False)
    phone = forms.CharField(max_length=15, help_text='This becomes their login, e.g. 0712345678')
    national_id = forms.CharField(max_length=20, required=False, label='National ID')
    email = forms.EmailField(required=False)
    unit = forms.ModelChoiceField(queryset=Unit.objects.none(), label='Vacant unit')
    start_date = forms.DateField(widget=forms.DateInput(attrs={'type': 'date'}), initial=date.today)
    deposit = forms.DecimalField(min_value=0, max_digits=10, decimal_places=2,
                                 required=False, initial=0, label='Deposit (KES)')

    def __init__(self, *args, owner=None, **kwargs):
        super().__init__(*args, **kwargs)
        qs = (Unit.objects.filter(block__owner=owner, is_active=True)
              .exclude(leases__is_active=True).select_related('block'))
        self.fields['unit'].queryset = qs
        self.fields['unit'].label_from_instance = (
            lambda u: f'{u.unit_number} - {u.block.name} (KES {u.monthly_rent:,.0f})')
        self._style()

    def clean_phone(self):
        phone = normalize_phone(self.cleaned_data['phone'])
        if not (len(phone) == 12 and phone.startswith('254')):
            raise ValidationError('Enter a valid Kenyan number, e.g. 0712345678.')
        if User.objects.filter(phone=phone).exists():
            raise ValidationError('A user with this phone number already exists.')
        return phone

    @transaction.atomic
    def save(self):
        d = self.cleaned_data
        temp_password = generate_temp_password()
        user = User.objects.create_user(
            phone=d['phone'], password=temp_password,
            first_name=d['first_name'], last_name=d['last_name'],
            email=d['email'], national_id=d['national_id'],
            role=User.Role.TENANT, must_change_password=True,
        )
        Lease.objects.create(
            tenant=user, unit=d['unit'], start_date=d['start_date'],
            rent_amount=d['unit'].monthly_rent, deposit=d['deposit'] or 0,
        )
        return user, temp_password
class MaintenanceTicketForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = MaintenanceTicket
        fields = ['category', 'title', 'description']
        labels = {'title': 'Issue summary', 'description': 'Details'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['title'].widget.attrs['placeholder'] = 'e.g. Kitchen tap is dripping'
        self.fields['description'].widget = forms.Textarea(
            attrs={'rows': 3, 'placeholder': 'Describe the problem and where it is.'})
        self._style()
import re

from django.conf import settings
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.core.exceptions import ValidationError
from django.db import models


def normalize_phone(raw):
    """Store every phone as 2547XXXXXXXX (the format Daraja requires)."""
    digits = re.sub(r'\D', '', raw or '')
    if digits.startswith('0') and len(digits) == 10:
        digits = '254' + digits[1:]
    elif len(digits) == 9 and digits[0] in '71':
        digits = '254' + digits
    return digits


# ---------------------------------------------------------------- Users
class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, phone, password, **extra):
        if not phone:
            raise ValueError('Phone number is required')
        user = self.model(phone=normalize_phone(phone), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, phone, password=None, **extra):
        extra.setdefault('is_staff', False)
        extra.setdefault('is_superuser', False)
        return self._create_user(phone, password, **extra)

    def create_superuser(self, phone, password=None, **extra):
        extra.setdefault('is_staff', True)
        extra.setdefault('is_superuser', True)
        extra.setdefault('role', User.Role.LANDLORD)
        return self._create_user(phone, password, **extra)


class User(AbstractUser):
    class Role(models.TextChoices):
        LANDLORD = 'landlord', 'Landlord'
        TENANT = 'tenant', 'Tenant'

    username = None
    phone = models.CharField(max_length=15, unique=True)
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.TENANT)
    national_id = models.CharField(max_length=20, blank=True)
    must_change_password = models.BooleanField(default=False)

    USERNAME_FIELD = 'phone'
    REQUIRED_FIELDS = ['first_name']

    objects = UserManager()

    def save(self, *args, **kwargs):
        self.phone = normalize_phone(self.phone)
        super().save(*args, **kwargs)

    @property
    def is_landlord(self):
        return self.role == self.Role.LANDLORD

    @property
    def is_tenant(self):
        return self.role == self.Role.TENANT

    @property
    def initials(self):
        letters = ''.join(part[0] for part in (self.first_name, self.last_name) if part)[:2].upper()
        return letters or (self.phone[-2:] if self.phone else '?')

    def __str__(self):
        return f'{self.get_full_name() or self.phone} ({self.role})'


# ---------------------------------------------------------------- Property
class Block(models.Model):
    # Phase 2: external landlords each own their blocks via this FK
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name='blocks', limit_choices_to={'role': 'landlord'},
    )
    name = models.CharField(max_length=50)                  # "Acacia"
    tagline = models.CharField(max_length=100, blank=True)  # "Single Rooms & Bedsitters"
    description = models.TextField(blank=True)
    amenities = models.TextField(blank=True, help_text='One amenity per line')
    photo = models.ImageField(upload_to='blocks/', blank=True)
    rent_min = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    rent_max = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    address = models.CharField(max_length=200, blank=True)
    is_active = models.BooleanField(default=True)  # Phase 2: hide unlisted blocks
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        unique_together = ('owner', 'name')

    def __str__(self):
        return self.name

    @property
    def amenities_list(self):
        return [a.strip() for a in self.amenities.splitlines() if a.strip()]

    @property
    def total_units(self):
        return self.units.filter(is_active=True).count()

    @property
    def vacant_count(self):
        return self.units.filter(is_active=True).exclude(leases__is_active=True).count()

    @property
    def listing_unit(self):
        """A representative active unit (every unit in a block shares type and rent)."""
        return self.units.filter(is_active=True).order_by('unit_number').first()

    @property
    def listing_rent(self):
        unit = self.listing_unit
        return unit.monthly_rent if unit else self.rent_min

    @property
    def listing_unit_type(self):
        unit = self.listing_unit
        return unit.unit_type if unit else self.tagline


class Unit(models.Model):
    block = models.ForeignKey(Block, on_delete=models.CASCADE, related_name='units')
    unit_number = models.CharField(max_length=20)           # "A-204"
    floor = models.PositiveSmallIntegerField(default=0)
    unit_type = models.CharField(max_length=50, help_text='e.g. Bedsitter, Single Room')
    size_sqm = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True)
    monthly_rent = models.DecimalField(max_digits=10, decimal_places=2)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['block__name', 'unit_number']
        unique_together = ('block', 'unit_number')

    def __str__(self):
        return f'{self.unit_number} - {self.block.name}'

    @property
    def current_lease(self):
        return self.leases.filter(is_active=True).select_related('tenant').first()

    @property
    def is_vacant(self):
        return not self.leases.filter(is_active=True).exists()


class Lease(models.Model):
    tenant = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name='leases', limit_choices_to={'role': 'tenant'},
    )
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name='leases')
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    rent_amount = models.DecimalField(max_digits=10, decimal_places=2)  # snapshot at signing
    deposit = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-start_date']
        constraints = [
            models.UniqueConstraint(
                fields=['unit'], condition=models.Q(is_active=True),
                name='one_active_lease_per_unit'),
            models.UniqueConstraint(
                fields=['tenant'], condition=models.Q(is_active=True),
                name='one_active_lease_per_tenant'),
        ]

    def clean(self):
        if self.tenant_id and self.tenant.role != User.Role.TENANT:
            raise ValidationError('Lease tenant must have the tenant role.')

    def __str__(self):
        return f'{self.tenant} -> {self.unit}'


# ---------------------------------------------------------------- Billing
class Invoice(models.Model):
    """Rent-only invoice, paid in full. Water is in the rent; electricity is not billed here."""

    class Status(models.TextChoices):
        UNPAID = 'UNPAID', 'Unpaid'
        PAID = 'PAID', 'Paid'

    class Method(models.TextChoices):
        MPESA = 'MPESA', 'M-Pesa'
        CASH = 'CASH', 'Cash'
        BANK = 'BANK', 'Bank transfer'
        OTHER = 'OTHER', 'Other'

    lease = models.ForeignKey(Lease, on_delete=models.PROTECT, related_name='invoices')
    period = models.DateField(help_text='First day of the billing month')
    due_date = models.DateField()

    rent_amount = models.DecimalField(max_digits=10, decimal_places=2)
    total_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0, editable=False)

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.UNPAID)
    paid_at = models.DateTimeField(null=True, blank=True)
    payment_method = models.CharField(max_length=10, choices=Method.choices, blank=True)
    payment_reference = models.CharField(max_length=60, blank=True)   # bank ref / cash note
    mpesa_receipt_number = models.CharField(max_length=30, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-period']
        unique_together = ('lease', 'period')

    def save(self, *args, **kwargs):
        self.total_amount = self.rent_amount
        super().save(*args, **kwargs)

    @property
    def receipt_reference(self):
        return self.mpesa_receipt_number or self.payment_reference

    @property
    def method_label(self):
        if self.payment_method:
            return self.get_payment_method_display()
        return 'M-Pesa' if self.mpesa_receipt_number else ''

    def __str__(self):
        return f'{self.lease.unit} {self.period:%b %Y} - {self.status}'


class MpesaPayment(models.Model):
    """One M-Pesa STK Push attempt against an invoice."""

    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        SUCCESS = 'SUCCESS', 'Success'
        FAILED = 'FAILED', 'Failed'

    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name='payments')
    phone = models.CharField(max_length=15)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    merchant_request_id = models.CharField(max_length=100, blank=True)
    checkout_request_id = models.CharField(max_length=100, blank=True, db_index=True)
    receipt_number = models.CharField(max_length=30, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    result_code = models.IntegerField(null=True, blank=True)
    result_desc = models.CharField(max_length=255, blank=True)
    transaction_date = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.receipt_number or "pending"} - KES {self.amount}'


# ---------------------------------------------------------------- Maintenance
class MaintenanceTicket(models.Model):
    class Category(models.TextChoices):
        PLUMBING = 'plumbing', 'Plumbing & Water'
        ELECTRICAL = 'electrical', 'Electrical'
        STRUCTURAL = 'structural', 'Structural / Doors / Windows'
        SECURITY = 'security', 'Security'
        OTHER = 'other', 'Other'

    class Status(models.TextChoices):
        OPEN = 'open', 'Open'
        IN_PROGRESS = 'in_progress', 'In Progress'
        RESOLVED = 'resolved', 'Resolved'

    tenant = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='tickets')
    unit = models.ForeignKey(Unit, on_delete=models.CASCADE, related_name='tickets')
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.OTHER)
    title = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.OPEN)
    landlord_note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.title} ({self.get_status_display()})'
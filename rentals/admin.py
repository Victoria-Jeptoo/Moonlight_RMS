from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.contrib.auth.forms import (
    UserChangeForm as DjangoUserChangeForm,
    UserCreationForm as DjangoUserCreationForm,
)

from .models import Block, Invoice, Lease, MaintenanceTicket, MpesaPayment, Unit, User


class UserCreationForm(DjangoUserCreationForm):
    class Meta:
        model = User
        fields = ('phone', 'first_name', 'last_name', 'role')


class UserChangeForm(DjangoUserChangeForm):
    class Meta:
        model = User
        fields = '__all__'


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    form = UserChangeForm
    add_form = UserCreationForm
    ordering = ('phone',)
    list_display = ('phone', 'first_name', 'last_name', 'role', 'must_change_password', 'is_active')
    list_filter = ('role', 'is_active')
    search_fields = ('phone', 'first_name', 'last_name', 'email')
    fieldsets = (
        (None, {'fields': ('phone', 'password')}),
        ('Personal info', {'fields': ('first_name', 'last_name', 'email', 'national_id')}),
        ('Role', {'fields': ('role', 'must_change_password')}),
        ('Permissions', {'fields': ('is_active', 'is_staff', 'is_superuser', 'groups', 'user_permissions')}),
        ('Dates', {'fields': ('last_login', 'date_joined')}),
    )
    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': ('phone', 'first_name', 'last_name', 'role', 'password1', 'password2'),
        }),
    )


class UnitInline(admin.TabularInline):
    model = Unit
    extra = 0


@admin.register(Block)
class BlockAdmin(admin.ModelAdmin):
    list_display = ('name', 'tagline', 'owner', 'rent_min', 'rent_max', 'is_active')
    inlines = [UnitInline]


@admin.register(Unit)
class UnitAdmin(admin.ModelAdmin):
    list_display = ('unit_number', 'block', 'unit_type', 'monthly_rent', 'is_active')
    list_filter = ('block', 'is_active')
    search_fields = ('unit_number',)


@admin.register(Lease)
class LeaseAdmin(admin.ModelAdmin):
    list_display = ('tenant', 'unit', 'start_date', 'rent_amount', 'is_active')
    list_filter = ('is_active', 'unit__block')


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ('lease', 'period', 'rent_amount', 'total_amount', 'status',
                    'payment_method', 'mpesa_receipt_number')
    list_filter = ('status', 'payment_method', 'period')
    readonly_fields = ('total_amount',)


@admin.register(MpesaPayment)
class MpesaPaymentAdmin(admin.ModelAdmin):
    list_display = ('receipt_number', 'invoice', 'phone', 'amount', 'status',
                    'checkout_request_id', 'created_at')
    list_filter = ('status',)


@admin.register(MaintenanceTicket)
class MaintenanceTicketAdmin(admin.ModelAdmin):
    list_display = ('title', 'unit', 'tenant', 'category', 'status', 'created_at')
    list_filter = ('status', 'category')
from django.contrib.auth.views import LogoutView
from django.urls import path

from . import api, views

urlpatterns = [
    path('', views.landing, name='landing'),
    path('login/', views.PortalLoginView.as_view(), name='login'),
    path('logout/', LogoutView.as_view(), name='logout'),
    path('change-password/', views.ForcedPasswordChangeView.as_view(), name='change_password'),
    path('portal/', views.portal_home, name='portal_home'),

    # landlord
    path('landlord/dashboard/', views.landlord_dashboard, name='landlord_dashboard'),
    path('landlord/units/add/', views.add_unit, name='add_unit'),
    path('landlord/tenants/register/', views.register_tenant, name='register_tenant'),
    path('landlord/leases/<int:pk>/end/', views.end_lease, name='end_lease'),
    path('landlord/billing/', views.landlord_billing, name='landlord_billing'),
    path('landlord/invoices/<int:pk>/record-payment/', views.record_payment, name='record_payment'),
    path('landlord/reports/rent.csv', views.export_rent_report, name='export_rent_report'),
    path('landlord/repairs/', views.landlord_repairs, name='landlord_repairs'),
    path('landlord/repairs/<int:pk>/update/', views.update_ticket, name='update_ticket'),

    # tenant
    path('tenant/dashboard/', views.tenant_dashboard, name='tenant_dashboard'),
    path('tenant/repairs/submit/', views.submit_ticket, name='submit_ticket'),
    path('tenant/pay/', views.pay_mpesa, name='pay_mpesa'),

    # M-Pesa / DRF
    path('api/mpesa/callback/<str:token>/', api.MpesaCallbackView.as_view(), name='mpesa_callback'),
    path('api/payments/<int:pk>/status/', api.PaymentStatusView.as_view(), name='payment_status'),
]
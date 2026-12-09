from django.contrib.auth.views import LogoutView
from django.urls import path

from . import views

urlpatterns = [
    path('', views.landing, name='landing'),
    path('login/', views.PortalLoginView.as_view(), name='login'),
    path('logout/', LogoutView.as_view(), name='logout'),
    path('change-password/', views.ForcedPasswordChangeView.as_view(), name='change_password'),
    path('portal/', views.portal_home, name='portal_home'),
    path('landlord/dashboard/', views.landlord_dashboard, name='landlord_dashboard'),
    path('tenant/dashboard/', views.tenant_dashboard, name='tenant_dashboard'),
    path('landlord/units/add/', views.add_unit, name='add_unit'),
    path('landlord/tenants/register/', views.register_tenant, name='register_tenant'),
    path('landlord/billing/', views.landlord_billing, name='landlord_billing'),
    path('tenant/repairs/submit/', views.submit_ticket, name='submit_ticket'),
    path('tenant/pay/', views.pay_mpesa, name='pay_mpesa'),
    path('landlord/repairs/', views.landlord_repairs, name='landlord_repairs'),
    path('landlord/repairs/<int:pk>/update/', views.update_ticket, name='update_ticket'), 
]
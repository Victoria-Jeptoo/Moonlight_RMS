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
]
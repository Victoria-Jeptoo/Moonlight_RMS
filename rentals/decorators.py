from functools import wraps

from django.contrib import messages
from django.shortcuts import redirect
from django.urls import reverse


def role_home(user):
    """Where each user should land after login."""
    if user.must_change_password:
        return reverse('change_password')
    if user.is_landlord:
        return reverse('landlord_dashboard')
    return reverse('tenant_dashboard')


def _role_required(role):
    def decorator(view_func):
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            user = request.user
            if not user.is_authenticated:
                return redirect('login')
            if user.role != role:
                messages.error(request, "You don't have access to that page.")
                return redirect(role_home(user))
            if user.must_change_password:
                return redirect('change_password')
            return view_func(request, *args, **kwargs)
        return wrapper
    return decorator


landlord_required = _role_required('landlord')
tenant_required = _role_required('tenant')
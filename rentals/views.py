from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import LoginView, PasswordChangeView
from django.shortcuts import redirect, render

from .decorators import landlord_required, role_home, tenant_required
from .forms import PhoneLoginForm
from .models import Block


def landing(request):
    blocks = Block.objects.filter(is_active=True)
    total_vacant = sum(b.vacant_count for b in blocks)
    return render(request, 'landing.html', {
        'blocks': blocks,
        'total_vacant': total_vacant,
    })


class PortalLoginView(LoginView):
    template_name = 'login.html'
    authentication_form = PhoneLoginForm
    redirect_authenticated_user = True

    def get_success_url(self):
        return role_home(self.request.user)


class ForcedPasswordChangeView(LoginRequiredMixin, PasswordChangeView):
    template_name = 'change_password.html'

    def form_valid(self, form):
        response = super().form_valid(form)
        user = self.request.user
        user.must_change_password = False
        user.save(update_fields=['must_change_password'])
        messages.success(self.request, 'Password updated successfully.')
        return response

    def get_success_url(self):
        return role_home(self.request.user)


def portal_home(request):
    """Navbar shortcut: send logged-in users to their dashboard."""
    if not request.user.is_authenticated:
        return redirect('login')
    return redirect(role_home(request.user))


# ---- Placeholder dashboards (replaced in Steps 3 and 4) ----
@landlord_required
def landlord_dashboard(request):
    return render(request, 'landlord_dashboard.html')


@tenant_required
def tenant_dashboard(request):
    return render(request, 'tenant_dashboard.html')
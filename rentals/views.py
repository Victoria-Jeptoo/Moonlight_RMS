from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import LoginView, PasswordChangeView
from django.db import transaction
from django.db.models import Prefetch, Sum
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .decorators import landlord_required, role_home, tenant_required
from .forms import PhoneLoginForm, TenantRegistrationForm, UnitForm
from .models import Block, Invoice, Lease, Unit


# ------------------------------------------------------------ public / auth
def landing(request):
    blocks = Block.objects.filter(is_active=True)
    total_vacant = sum(b.vacant_count for b in blocks)
    return render(request, 'landing.html', {'blocks': blocks, 'total_vacant': total_vacant})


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
    if not request.user.is_authenticated:
        return redirect('login')
    return redirect(role_home(request.user))


# ------------------------------------------------------------ landlord helpers
def _selected_blocks(request):
    """Blocks owned by this landlord + the optional ?block=<id> filter."""
    blocks = Block.objects.filter(owner=request.user)
    selected = None
    bid = request.GET.get('block', '')
    if bid.isdigit():
        selected = blocks.filter(pk=bid).first()
    scope = blocks.filter(pk=selected.pk) if selected else blocks
    return blocks, selected, scope


STATUS_LABELS = {
    'vacant': 'Vacant', 'paid': 'Paid', 'pending': 'Pending',
    'arrears': 'Arrears', 'unbilled': 'Not billed',
}


def _dashboard_context(request, unit_form=None, tenant_form=None, open_modal=None):
    blocks, selected, scope = _selected_blocks(request)
    period = timezone.localdate().replace(day=1)

    units = list(
        Unit.objects.filter(block__in=scope, is_active=True)
        .select_related('block')
        .prefetch_related(Prefetch(
            'leases',
            queryset=Lease.objects.filter(is_active=True).select_related('tenant'),
            to_attr='active_leases'))
    )
    lease_ids = [u.active_leases[0].id for u in units if u.active_leases]
    invoices_by_lease = {}
    for inv in Invoice.objects.filter(lease_id__in=lease_ids):
        invoices_by_lease.setdefault(inv.lease_id, []).append(inv)

    rows, occupied, arrears_count = [], 0, 0
    for u in units:
        lease = u.active_leases[0] if u.active_leases else None
        balance = 0
        if not lease:
            status = 'vacant'
        else:
            occupied += 1
            invs = invoices_by_lease.get(lease.id, [])
            unpaid = [i for i in invs if i.status == Invoice.Status.UNPAID]
            balance = sum(i.total_amount for i in unpaid)
            if any(i.period < period for i in unpaid):
                status = 'arrears'
                arrears_count += 1
            elif unpaid:
                status = 'pending'
            elif any(i.period == period for i in invs):
                status = 'paid'
            else:
                status = 'unbilled'
        rows.append({'unit': u, 'lease': lease, 'balance': balance,
                     'status': status, 'status_label': STATUS_LABELS[status]})

    collected = Invoice.objects.filter(
        lease__unit__block__in=scope, status=Invoice.Status.PAID, period=period,
    ).aggregate(t=Sum('total_amount'))['t'] or 0
    arrears = Invoice.objects.filter(
        lease__unit__block__in=scope, status=Invoice.Status.UNPAID, period__lt=period,
    ).aggregate(t=Sum('total_amount'))['t'] or 0

    total = len(units)
    stats = {
        'total': total, 'occupied': occupied, 'vacant': total - occupied,
        'occupancy_pct': round(occupied * 100 / total) if total else 0,
        'collected': collected, 'arrears': arrears, 'arrears_count': arrears_count,
    }

    tenant_form = tenant_form or TenantRegistrationForm(owner=request.user)
    unit_form = unit_form or UnitForm(owner=request.user, initial={'block': selected})

    return {
        'active': 'overview', 'blocks': blocks, 'selected': selected, 'period': period,
        'stats': stats, 'rows': rows,
        'unit_form': unit_form, 'tenant_form': tenant_form,
        'has_vacant': tenant_form.fields['unit'].queryset.exists(),
        'open_modal': open_modal,
    }


# ------------------------------------------------------------ landlord views
@landlord_required
def landlord_dashboard(request):
    return render(request, 'landlord_dashboard.html', _dashboard_context(request))


@landlord_required
@require_POST
def add_unit(request):
    form = UnitForm(request.POST, owner=request.user)
    if form.is_valid():
        unit = form.save()
        messages.success(request, f'Unit {unit.unit_number} added to {unit.block.name}.')
        return redirect('landlord_dashboard')
    return render(request, 'landlord_dashboard.html',
                  _dashboard_context(request, unit_form=form, open_modal='unitModal'))


@landlord_required
@require_POST
def register_tenant(request):
    form = TenantRegistrationForm(request.POST, owner=request.user)
    if form.is_valid():
        unit = form.cleaned_data['unit']
        user, temp_password = form.save()
        messages.success(
            request,
            f'{user.get_full_name()} registered in {unit}. '
            f'Login phone: 0{user.phone[3:]} | Temporary password: {temp_password} '
            f'- share it with the tenant now, it will not be shown again.')
        return redirect('landlord_dashboard')
    return render(request, 'landlord_dashboard.html',
                  _dashboard_context(request, tenant_form=form, open_modal='tenantModal'))


def _parse_period(raw):
    try:
        return datetime.strptime(raw, '%Y-%m').date()
    except (TypeError, ValueError):
        return timezone.localdate().replace(day=1)


@landlord_required
def landlord_billing(request):
    blocks, selected, scope = _selected_blocks(request)
    period = _parse_period(request.GET.get('month'))
    next_month = (period.replace(day=28) + timedelta(days=4)).replace(day=1)
    due_date = period.replace(day=min(int(getattr(settings, 'RENT_DUE_DAY', 5)), 28))

    leases = list(
        Lease.objects.filter(unit__block__in=scope, is_active=True, start_date__lt=next_month)
        .select_related('tenant', 'unit__block').order_by('unit__block__name', 'unit__unit_number')
    )
    existing = {i.lease_id: i for i in Invoice.objects.filter(lease__in=leases, period=period)}
    last_reading = {}
    for inv in (Invoice.objects.filter(lease__in=leases, period__lt=period)
                .order_by('lease_id', '-period')):
        last_reading.setdefault(inv.lease_id, inv.water_current)

    rows = []
    for lease in leases:
        has_prev = lease.id in last_reading
        rows.append({
            'lease': lease,
            'invoice': existing.get(lease.id),
            'prev': last_reading.get(lease.id, Decimal('0')),
            'prev_editable': not has_prev,   # first bill: landlord enters starting meter reading
            'rate': lease.unit.block.water_rate_per_unit,
            'posted_previous': '', 'posted_current': '',
        })

    if request.method == 'POST':
        to_create, errors = [], []
        for r in rows:
            if r['invoice']:
                continue
            lid = r['lease'].id
            prev_raw = request.POST.get(f'previous_{lid}', '').strip()
            cur_raw = request.POST.get(f'current_{lid}', '').strip()
            r['posted_previous'], r['posted_current'] = prev_raw, cur_raw
            label = r['lease'].unit.unit_number
            try:
                prev = Decimal(prev_raw) if (r['prev_editable'] and prev_raw) else r['prev']
                cur = Decimal(cur_raw) if cur_raw else prev
            except InvalidOperation:
                errors.append(f'{label}: meter readings must be numbers.')
                continue
            if prev < 0 or cur < prev:
                errors.append(f'{label}: current reading cannot be lower than the previous reading.')
                continue
            to_create.append((r['lease'], prev, cur))

        if errors:
            for e in errors:
                messages.error(request, e)
        elif not to_create:
            messages.info(request, 'Nothing to generate. Everyone is already billed for this month.')
        else:
            with transaction.atomic():
                for lease, prev, cur in to_create:
                    Invoice.objects.create(
                        lease=lease, period=period, due_date=due_date,
                        rent_amount=lease.rent_amount,
                        water_previous=prev, water_current=cur,
                        water_rate=lease.unit.block.water_rate_per_unit)
            messages.success(request, f'Generated {len(to_create)} invoice(s) for {period:%B %Y}.')
            return redirect(request.get_full_path())

    return render(request, 'landlord_billing.html', {
        'active': 'billing', 'blocks': blocks, 'selected': selected, 'period': period,
        'rows': rows, 'unbilled_count': sum(1 for r in rows if not r['invoice']),
        'due_date': due_date,
    })


# ------------------------------------------------------------ tenant (placeholder until Step 4)
@tenant_required
def tenant_dashboard(request):
    return render(request, 'tenant_dashboard.html')
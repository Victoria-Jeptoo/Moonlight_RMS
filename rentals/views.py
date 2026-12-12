import csv
from datetime import datetime, timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import LoginView, PasswordChangeView, PasswordResetConfirmView
from django.db import transaction
from django.db.models import Prefetch, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from .decorators import landlord_required, role_home, tenant_required
from .forms import MaintenanceTicketForm, PhoneLoginForm, TenantRegistrationForm, UnitForm
from .models import (Block, Invoice, Lease, MaintenanceTicket, MpesaPayment, Unit,
                     normalize_phone)
from .mpesa import MpesaError, stk_push


# ------------------------------------------------------------ small helpers
def _redirect_next(request, default_name):
    """Go back to the page the form was posted from, if it is a safe local URL."""
    next_url = request.POST.get('next', '')
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        return redirect(next_url)
    return redirect(default_name)


def _csv_safe(value):
    """Stop spreadsheet formula injection in exported text cells."""
    text = str(value)
    return "'" + text if text[:1] in ('=', '+', '-', '@') else text


# ------------------------------------------------------------ public / auth
def landing(request):
    blocks = Block.objects.filter(is_active=True)
    total_vacant = sum(b.vacant_count for b in blocks)
    return render(request, 'landing.html', {'blocks': blocks, 'total_vacant': total_vacant})


class PortalLoginView(LoginView):
    template_name = 'login.html'
    authentication_form = PhoneLoginForm
    redirect_authenticated_user = True

    def form_valid(self, form):
        response = super().form_valid(form)
        if self.request.POST.get('remember_me'):
            self.request.session.set_expiry(60 * 60 * 24 * 30)   # stay signed in for 30 days
        else:
            self.request.session.set_expiry(0)                   # sign out when the browser closes
        return response

    def get_success_url(self):
        return role_home(self.request.user)


class ForcedPasswordChangeView(LoginRequiredMixin, PasswordChangeView):
    template_name = 'change_password.html'

    def form_valid(self, form):
        # clear the flag BEFORE super(): it saves the user and computes the redirect
        form.user.must_change_password = False
        response = super().form_valid(form)
        messages.success(self.request, 'Password updated successfully.')
        return response

    def get_success_url(self):
        return role_home(self.request.user)


class PortalPasswordResetConfirmView(PasswordResetConfirmView):
    template_name = 'auth/password_reset_confirm.html'

    def form_valid(self, form):
        form.user.must_change_password = False   # saved along with the new password
        return super().form_valid(form)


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


@landlord_required
@require_POST
def end_lease(request, pk):
    """Move-out: close the lease so the unit becomes vacant and billing stops."""
    lease = get_object_or_404(
        Lease.objects.select_related('tenant', 'unit'),
        pk=pk, unit__block__owner=request.user, is_active=True)
    balance = lease.invoices.filter(status=Invoice.Status.UNPAID).aggregate(
        t=Sum('total_amount'))['t'] or 0

    with transaction.atomic():
        lease.is_active = False
        lease.end_date = timezone.localdate()
        lease.save()
        deactivated = False
        if request.POST.get('deactivate'):
            lease.tenant.is_active = False
            lease.tenant.save(update_fields=['is_active'])
            deactivated = True

    msg = f'Lease ended. {lease.unit.unit_number} is now vacant.'
    if deactivated:
        msg += f' {lease.tenant.get_full_name()} can no longer sign in.'
    if balance:
        msg += f' Outstanding balance on record: KES {balance:,.0f}.'
    messages.success(request, msg)
    return redirect('landlord_dashboard')


def _parse_period(raw):
    try:
        return datetime.strptime(raw, '%Y-%m').date()
    except (TypeError, ValueError):
        return timezone.localdate().replace(day=1)


@landlord_required
def landlord_billing(request):
    """Rent-only invoices (water is included in rent; electricity is not billed here)."""
    blocks, selected, scope = _selected_blocks(request)
    period = _parse_period(request.GET.get('month'))
    next_month = (period.replace(day=28) + timedelta(days=4)).replace(day=1)
    due_date = period.replace(day=min(int(getattr(settings, 'RENT_DUE_DAY', 5)), 28))

    leases = list(
        Lease.objects.filter(unit__block__in=scope, is_active=True, start_date__lt=next_month)
        .select_related('tenant', 'unit__block')
        .order_by('unit__block__name', 'unit__unit_number')
    )
    existing = {i.lease_id: i for i in Invoice.objects.filter(lease__in=leases, period=period)}
    rows = [{'lease': l, 'invoice': existing.get(l.id)} for l in leases]
    unbilled = [r['lease'] for r in rows if not r['invoice']]

    if request.method == 'POST':
        if not unbilled:
            messages.info(request, 'Nothing to generate. Everyone is already billed for this month.')
        else:
            with transaction.atomic():
                for lease in unbilled:
                    Invoice.objects.create(
                        lease=lease, period=period, due_date=due_date,
                        rent_amount=lease.rent_amount)
            messages.success(request, f'Generated {len(unbilled)} invoice(s) for {period:%B %Y}.')
        return redirect(request.get_full_path())

    return render(request, 'landlord_billing.html', {
        'active': 'billing', 'blocks': blocks, 'selected': selected, 'period': period,
        'rows': rows, 'unbilled_count': len(unbilled), 'due_date': due_date,
    })


@landlord_required
@require_POST
def record_payment(request, pk):
    """Mark an invoice paid for cash / bank / other payments made outside M-Pesa."""
    method = request.POST.get('method', '')
    reference = request.POST.get('reference', '').strip()[:60]

    if method not in (Invoice.Method.CASH, Invoice.Method.BANK, Invoice.Method.OTHER):
        messages.error(request, 'Choose how the payment was made.')
        return _redirect_next(request, 'landlord_billing')
    if method != Invoice.Method.CASH and not reference:
        messages.error(request, 'Enter a reference (bank slip number or short note) for this payment.')
        return _redirect_next(request, 'landlord_billing')

    with transaction.atomic():
        invoice = get_object_or_404(
            Invoice.objects.select_for_update().select_related('lease__unit', 'lease__tenant'),
            pk=pk, lease__unit__block__owner=request.user)
        if invoice.status == Invoice.Status.PAID:
            messages.info(request, 'That invoice is already paid.')
        else:
            invoice.status = Invoice.Status.PAID
            invoice.paid_at = timezone.now()
            invoice.payment_method = method
            invoice.payment_reference = reference
            invoice.save()
            messages.success(
                request,
                f'{invoice.lease.unit.unit_number} {invoice.period:%B %Y} marked paid '
                f'({invoice.get_payment_method_display()}).')
    return _redirect_next(request, 'landlord_billing')


@landlord_required
def export_rent_report(request):
    """Download the selected month's invoices (optionally one block) as a CSV."""
    _, selected, scope = _selected_blocks(request)
    period = _parse_period(request.GET.get('month'))
    invoices = (Invoice.objects.filter(lease__unit__block__in=scope, period=period)
                .select_related('lease__tenant', 'lease__unit__block')
                .order_by('lease__unit__block__name', 'lease__unit__unit_number'))

    filename = f'rent-report-{period:%Y-%m}'
    if selected:
        filename += f'-{slugify(selected.name)}'
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="{filename}.csv"'
    response.write('\ufeff')   # lets Excel read UTF-8 correctly

    writer = csv.writer(response)
    writer.writerow(['Block', 'Unit', 'Tenant', 'Phone', 'Period', 'Rent (KES)', 'Due date',
                     'Status', 'Paid on', 'Method', 'Reference'])
    billed = collected = 0
    for inv in invoices:
        lease = inv.lease
        billed += inv.total_amount
        if inv.status == Invoice.Status.PAID:
            collected += inv.total_amount
        writer.writerow([
            _csv_safe(lease.unit.block.name), _csv_safe(lease.unit.unit_number),
            _csv_safe(lease.tenant.get_full_name()), f'0{lease.tenant.phone[3:]}',
            f'{inv.period:%B %Y}', f'{inv.total_amount:.2f}', inv.due_date.isoformat(),
            inv.get_status_display(),
            timezone.localtime(inv.paid_at).strftime('%Y-%m-%d %H:%M') if inv.paid_at else '',
            inv.method_label, _csv_safe(inv.receipt_reference),
        ])
    writer.writerow([])
    writer.writerow(['Total billed', '', '', '', '', f'{billed:.2f}'])
    writer.writerow(['Total collected', '', '', '', '', f'{collected:.2f}'])
    writer.writerow(['Outstanding', '', '', '', '', f'{billed - collected:.2f}'])
    return response


# ------------------------------------------------------------ landlord: repair requests
@landlord_required
def landlord_repairs(request):
    blocks, selected, scope = _selected_blocks(request)
    base = MaintenanceTicket.objects.filter(unit__block__in=scope)

    counts = {value: base.filter(status=value).count()
              for value, _label in MaintenanceTicket.Status.choices}
    counts['all'] = sum(counts.values())

    status = request.GET.get('status', '')
    tickets = base.select_related('tenant', 'unit__block')
    if status in counts and status != 'all':
        tickets = tickets.filter(status=status)
    else:
        status = ''

    return render(request, 'landlord_repairs.html', {
        'active': 'repairs', 'blocks': blocks, 'selected': selected,
        'tickets': tickets, 'counts': counts, 'status': status,
        'status_choices': MaintenanceTicket.Status.choices,
    })


@landlord_required
@require_POST
def update_ticket(request, pk):
    ticket = get_object_or_404(MaintenanceTicket, pk=pk, unit__block__owner=request.user)
    status = request.POST.get('status', '')
    if status not in dict(MaintenanceTicket.Status.choices):
        messages.error(request, 'Choose a valid status.')
    else:
        ticket.status = status
        ticket.landlord_note = request.POST.get('note', '').strip()[:255]
        ticket.save()
        messages.success(request, f'"{ticket.title}" updated to {ticket.get_status_display()}.')
    return _redirect_next(request, 'landlord_repairs')


# ------------------------------------------------------------ tenant views
def _tenant_context(request, ticket_form=None):
    user = request.user
    today = timezone.localdate()
    lease = user.leases.filter(is_active=True).select_related('unit__block').first()

    unpaid = []
    if lease:
        for inv in lease.invoices.filter(status=Invoice.Status.UNPAID).order_by('period'):
            unpaid.append({'inv': inv, 'overdue': inv.due_date < today})

    receipts = (Invoice.objects.filter(lease__tenant=user, status=Invoice.Status.PAID)
                .select_related('lease__unit').order_by('-paid_at', '-period'))
    tickets = MaintenanceTicket.objects.filter(tenant=user).select_related('unit')

    # a payment the tenant is currently waiting on (?paying=<id> after pressing Pay)
    paying = None
    pid = request.GET.get('paying', '')
    if pid.isdigit():
        paying = MpesaPayment.objects.filter(
            pk=pid, invoice__lease__tenant=user, status=MpesaPayment.Status.PENDING).first()

    return {
        'lease': lease,
        'unpaid': unpaid,
        'total_due': sum(x['inv'].total_amount for x in unpaid),
        'any_overdue': any(x['overdue'] for x in unpaid),
        'receipts': receipts,
        'tickets': tickets,
        'paying': paying,
        'ticket_form': ticket_form or MaintenanceTicketForm(),
    }


def _tenant_page(request, template, active, **extra):
    ctx = _tenant_context(request, ticket_form=extra.pop('ticket_form', None))
    ctx['active'] = active
    ctx.update(extra)
    return render(request, template, ctx)


@tenant_required
def tenant_dashboard(request):
    return _tenant_page(request, 'tenant_dashboard.html', 'dashboard')


@tenant_required
def tenant_unit(request):
    return _tenant_page(request, 'tenant_unit.html', 'unit')


@tenant_required
def tenant_receipts(request):
    total_paid = (Invoice.objects.filter(lease__tenant=request.user, status=Invoice.Status.PAID)
                  .aggregate(t=Sum('total_amount'))['t'] or 0)
    return _tenant_page(request, 'tenant_receipts.html', 'receipts', total_paid=total_paid)


@tenant_required
def tenant_repairs(request):
    return _tenant_page(request, 'tenant_repairs.html', 'repairs')


@tenant_required
def tenant_profile(request):
    return _tenant_page(request, 'tenant_profile.html', 'profile')


@tenant_required
@require_POST
def submit_ticket(request):
    lease = request.user.leases.filter(is_active=True).select_related('unit').first()
    if not lease:
        messages.error(request, 'You need an active unit before you can report an issue.')
        return redirect('tenant_repairs')

    form = MaintenanceTicketForm(request.POST)
    if form.is_valid():
        ticket = form.save(commit=False)
        ticket.tenant = request.user
        ticket.unit = lease.unit
        ticket.save()
        messages.success(request, 'Repair request submitted. You can track its status below.')
        return redirect('tenant_repairs')
    return _tenant_page(request, 'tenant_repairs.html', 'repairs', ticket_form=form)


@tenant_required
@require_POST
def pay_mpesa(request):
    """Start an M-Pesa STK Push for the FULL invoice. The callback marks it paid."""
    phone = normalize_phone(request.POST.get('phone', ''))
    if not (len(phone) == 12 and phone.startswith('254')):
        messages.error(request, 'Enter a valid Safaricom number, e.g. 0712345678.')
        return redirect('tenant_dashboard')

    pk = request.POST.get('invoice', '')
    invoice = None
    if pk.isdigit():
        invoice = (Invoice.objects.select_related('lease__unit')
                   .filter(pk=pk, lease__tenant=request.user, status=Invoice.Status.UNPAID).first())
    if not invoice:
        messages.error(request, 'That invoice could not be found or is already paid.')
        return redirect('tenant_dashboard')

    amount = int(invoice.total_amount)
    if amount < 1:
        messages.error(request, 'This invoice has no amount to pay.')
        return redirect('tenant_dashboard')

    dashboard = reverse('tenant_dashboard')

    # avoid double prompts if one was sent in the last 2 minutes
    recent = invoice.payments.filter(
        status=MpesaPayment.Status.PENDING,
        created_at__gte=timezone.now() - timedelta(minutes=2)).first()
    if recent:
        messages.info(request, 'A payment request is already waiting. Check your phone for the M-Pesa prompt.')
        return redirect(f'{dashboard}?paying={recent.pk}')

    payment = MpesaPayment.objects.create(invoice=invoice, phone=phone, amount=amount)
    try:
        data = stk_push(phone=phone, amount=amount,
                        account_reference=invoice.lease.unit.unit_number, description='Rent')
    except MpesaError as exc:
        payment.status = MpesaPayment.Status.FAILED
        payment.result_desc = str(exc)[:255]
        payment.save()
        messages.error(request, f'Could not start the M-Pesa payment: {exc}')
        return redirect('tenant_dashboard')

    payment.merchant_request_id = data.get('MerchantRequestID', '')
    payment.checkout_request_id = data.get('CheckoutRequestID', '')
    payment.save()
    messages.info(request, f'M-Pesa prompt sent to 0{phone[3:]}. Enter your PIN to complete the payment.')
    return redirect(f'{dashboard}?paying={payment.pk}')
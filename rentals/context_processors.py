from django.conf import settings


def property_info(request):
    ctx = {
        'PROPERTY': {
            'name': settings.PROPERTY_NAME,
            'phone': settings.PROPERTY_PHONE,
            'whatsapp': settings.PROPERTY_WHATSAPP,
            'email': settings.PROPERTY_EMAIL,
            'location': settings.PROPERTY_LOCATION,
        }
    }

    user = getattr(request, 'user', None)
    if user is not None and user.is_authenticated:
        from .models import MaintenanceTicket   # imported here so apps are fully loaded
        if user.is_landlord:
            ctx['open_ticket_count'] = (MaintenanceTicket.objects
                                        .filter(unit__block__owner=user)
                                        .exclude(status='resolved').count())
        elif user.is_tenant:
            ctx['open_ticket_count'] = (MaintenanceTicket.objects
                                        .filter(tenant=user)
                                        .exclude(status='resolved').count())
    return ctx
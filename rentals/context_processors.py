from django.conf import settings


def property_info(request):
    return {
        'PROPERTY': {
            'name': settings.PROPERTY_NAME,
            'phone': settings.PROPERTY_PHONE,
            'whatsapp': settings.PROPERTY_WHATSAPP,
            'email': settings.PROPERTY_EMAIL,
            'location': settings.PROPERTY_LOCATION,
        }
    }
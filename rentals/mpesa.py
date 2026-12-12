import base64
import logging

import requests
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)
TIMEOUT = 25


class MpesaError(Exception):
    """Raised with a user-readable message when an M-Pesa call fails."""


def _base_url():
    if settings.MPESA_ENV == 'production':
        return 'https://api.safaricom.co.ke'
    return 'https://sandbox.safaricom.co.ke'


def _check_config():
    required = ('MPESA_CONSUMER_KEY', 'MPESA_CONSUMER_SECRET', 'MPESA_SHORTCODE',
                'MPESA_PASSKEY', 'MPESA_CALLBACK_URL')
    missing = [name for name in required if not getattr(settings, name, '')]
    if missing:
        logger.error('M-Pesa settings missing: %s', missing)
        detail = f' (missing: {", ".join(missing)})' if settings.DEBUG else ''
        raise MpesaError('Payments are temporarily unavailable.' + detail)


def get_access_token():
    url = f'{_base_url()}/oauth/v1/generate?grant_type=client_credentials'
    try:
        r = requests.get(
            url, auth=(settings.MPESA_CONSUMER_KEY, settings.MPESA_CONSUMER_SECRET),
            timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()['access_token']
    except (requests.RequestException, KeyError, ValueError) as exc:
        logger.exception('Daraja authentication failed')
        raise MpesaError('Could not authenticate with M-Pesa. Check the app credentials.') from exc


def stk_push(phone, amount, account_reference, description='Rent'):
    """Send an STK Push prompt. phone must be 2547XXXXXXXX, amount whole shillings."""
    _check_config()
    token = get_access_token()

    timestamp = timezone.localtime().strftime('%Y%m%d%H%M%S')
    password = base64.b64encode(
        f'{settings.MPESA_SHORTCODE}{settings.MPESA_PASSKEY}{timestamp}'.encode()
    ).decode()

    payload = {
        'BusinessShortCode': settings.MPESA_SHORTCODE,
        'Password': password,
        'Timestamp': timestamp,
        'TransactionType': settings.MPESA_TRANSACTION_TYPE,
        'Amount': int(amount),
        'PartyA': int(phone),
        'PartyB': settings.MPESA_PARTY_B,
        'PhoneNumber': int(phone),
        'CallBackURL': settings.MPESA_CALLBACK_URL,
        'AccountReference': str(account_reference)[:12],
        'TransactionDesc': str(description)[:13],
    }
    try:
        r = requests.post(
            f'{_base_url()}/mpesa/stkpush/v1/processrequest', json=payload,
            headers={'Authorization': f'Bearer {token}'}, timeout=TIMEOUT)
        data = r.json()
    except (requests.RequestException, ValueError) as exc:
        logger.exception('STK push request failed')
        raise MpesaError('Could not reach M-Pesa. Please try again.') from exc

    if str(data.get('ResponseCode')) != '0':
        logger.error('STK push rejected: %s', data)
        raise MpesaError(data.get('errorMessage') or data.get('ResponseDescription')
                         or 'M-Pesa rejected the request.')
    return data
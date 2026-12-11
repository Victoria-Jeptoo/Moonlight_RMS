import hmac
import logging
from datetime import datetime
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Invoice, MpesaPayment

logger = logging.getLogger(__name__)
ACK = {'ResultCode': 0, 'ResultDesc': 'Accepted'}


def _parse_mpesa_date(value):
    try:
        naive = datetime.strptime(str(value), '%Y%m%d%H%M%S')
        return timezone.make_aware(naive)
    except (TypeError, ValueError):
        return None


class MpesaCallbackView(APIView):
    """Safaricom posts the STK Push result here. No login, so the URL carries a secret token."""
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request, token):
        if not settings.MPESA_CALLBACK_SECRET or not hmac.compare_digest(
                token, settings.MPESA_CALLBACK_SECRET):
            return Response(status=404)

        try:
            cb = request.data['Body']['stkCallback']
            checkout_id = cb['CheckoutRequestID']
            result_code = int(cb['ResultCode'])
        except (KeyError, TypeError, ValueError):
            logger.warning('Malformed M-Pesa callback: %s', request.data)
            return Response(ACK)

        with transaction.atomic():
            payment = (MpesaPayment.objects.select_for_update().select_related('invoice')
                       .filter(checkout_request_id=checkout_id).first())
            if payment is None or payment.status != MpesaPayment.Status.PENDING:
                return Response(ACK)   # unknown or already processed (idempotent)

            payment.result_code = result_code
            payment.result_desc = str(cb.get('ResultDesc', ''))[:255]

            if result_code == 0:
                items = (cb.get('CallbackMetadata') or {}).get('Item', [])
                meta = {i.get('Name'): i.get('Value') for i in items}
                try:
                    if Decimal(str(meta.get('Amount'))) != payment.amount:
                        logger.warning('Amount mismatch on %s: paid %s, expected %s',
                                       checkout_id, meta.get('Amount'), payment.amount)
                except InvalidOperation:
                    pass

                payment.status = MpesaPayment.Status.SUCCESS
                payment.receipt_number = str(meta.get('MpesaReceiptNumber', ''))[:30]
                payment.transaction_date = _parse_mpesa_date(meta.get('TransactionDate'))
                payment.save()

                invoice = payment.invoice
                if invoice.status != Invoice.Status.PAID:
                    invoice.status = Invoice.Status.PAID
                    invoice.paid_at = payment.transaction_date or timezone.now()
                    invoice.mpesa_receipt_number = payment.receipt_number
                    invoice.save()
            else:
                payment.status = MpesaPayment.Status.FAILED
                payment.save()

        return Response(ACK)


class PaymentStatusView(APIView):
    """The tenant dashboard polls this while waiting for the PIN prompt to be completed."""
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        payment = get_object_or_404(MpesaPayment, pk=pk, invoice__lease__tenant=request.user)
        return Response({
            'status': payment.status,
            'receipt': payment.receipt_number,
            'message': payment.result_desc,
        })
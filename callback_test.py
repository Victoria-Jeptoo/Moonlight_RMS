import os
import sys

import requests
from dotenv import load_dotenv

load_dotenv()

secret = os.getenv('MPESA_CALLBACK_SECRET', '')
checkout_id = sys.argv[1] if len(sys.argv) > 1 else 'ws_CO_TEST1'
amount = int(sys.argv[2]) if len(sys.argv) > 2 else 4500
result_code = int(sys.argv[3]) if len(sys.argv) > 3 else 0

callback = {
    'MerchantRequestID': 'x',
    'CheckoutRequestID': checkout_id,
    'ResultCode': result_code,
    'ResultDesc': ('The service request is processed successfully.'
                   if result_code == 0 else 'Request cancelled by user'),
}
if result_code == 0:
    callback['CallbackMetadata'] = {'Item': [
        {'Name': 'Amount', 'Value': amount},
        {'Name': 'MpesaReceiptNumber', 'Value': 'TEST123ABC'},
        {'Name': 'TransactionDate', 'Value': 20261210120000},
        {'Name': 'PhoneNumber', 'Value': 254712345678},
    ]}

url = f'http://127.0.0.1:8000/api/mpesa/callback/{secret}/'
r = requests.post(url, json={'Body': {'stkCallback': callback}}, timeout=10)
print(r.status_code, r.text)
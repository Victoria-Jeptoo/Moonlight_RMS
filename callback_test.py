import getpass
import os
import sys

import requests
from dotenv import load_dotenv

load_dotenv()

flags = [a for a in sys.argv[1:] if a.startswith('--')]
args = [a for a in sys.argv[1:] if not a.startswith('--')]
base = next((f.split('=', 1)[1] for f in flags if f.startswith('--base=')), 'http://127.0.0.1:8000').rstrip('/')

checkout_id = args[0] if len(args) > 0 else 'ws_CO_TEST1'
amount = int(args[1]) if len(args) > 1 else 1
result_code = int(args[2]) if len(args) > 2 else 0

if base.startswith(('http://127.0.0.1', 'http://localhost')):
    secret = os.getenv('MPESA_CALLBACK_SECRET', '')
else:
    secret = getpass.getpass('Live callback secret (hidden): ')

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
        {'Name': 'TransactionDate', 'Value': 20261213120000},
        {'Name': 'PhoneNumber', 'Value': 254712345678},
    ]}

r = requests.post(f'{base}/api/mpesa/callback/{secret}/',
                  json={'Body': {'stkCallback': callback}}, timeout=15)
print(r.status_code, r.text)
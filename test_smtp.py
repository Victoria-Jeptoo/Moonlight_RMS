import os
import smtplib

from dotenv import load_dotenv

load_dotenv()
user = os.getenv('SMTP_USER', '')
password = os.getenv('SMTP_PASSWORD', '')
print('User:', user, '| Password length:', len(password))

for port in (587, 465):
    try:
        if port == 465:
            server = smtplib.SMTP_SSL('smtp.gmail.com', port, timeout=20)
        else:
            server = smtplib.SMTP('smtp.gmail.com', port, timeout=20)
            server.starttls()
        with server:
            server.login(user, password)
        print(port, 'LOGIN OK')
    except Exception as exc:
        print(port, 'FAILED:', type(exc).__name__, exc)
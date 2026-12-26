"""Minimal Safaricom Daraja client: OAuth token and STK Push initiation."""
import base64
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from django.conf import settings

TIMEOUT = 30
EAT = ZoneInfo('Africa/Nairobi')
REQUIRED_SETTINGS = (
    'MPESA_CONSUMER_KEY', 'MPESA_CONSUMER_SECRET', 'MPESA_SHORTCODE',
    'MPESA_PASSKEY', 'MPESA_CALLBACK_URL', 'MPESA_CALLBACK_TOKEN',
)


class DarajaError(Exception):
    """Daraja could not be reached or rejected the request."""


class DarajaNotConfigured(DarajaError):
    """Required MPESA_* settings are missing."""


class DarajaClient:
    def __init__(self):
        missing = [name for name in REQUIRED_SETTINGS if not getattr(settings, name)]
        if missing:
            raise DarajaNotConfigured(f"Missing M-Pesa settings: {', '.join(missing)}")
        self.base_url = settings.MPESA_BASE_URL.rstrip('/')

    def _send(self, method, path, **kwargs):
        try:
            response = method(f'{self.base_url}{path}', timeout=TIMEOUT, **kwargs)
            data = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise DarajaError(f'Daraja request failed: {exc}') from exc
        if not response.ok:
            detail = data.get('errorMessage') if isinstance(data, dict) else None
            raise DarajaError(detail or f'Daraja returned HTTP {response.status_code}.')
        return data

    def get_access_token(self) -> str:
        data = self._send(
            requests.get, '/oauth/v1/generate',
            params={'grant_type': 'client_credentials'},
            auth=(settings.MPESA_CONSUMER_KEY, settings.MPESA_CONSUMER_SECRET),
        )
        token = data.get('access_token')
        if not token:
            raise DarajaError('Daraja did not return an access token.')
        return token

    def stk_push(self, phone: str, amount: int, account_reference: str,
                 description: str = 'Service fee') -> dict:
        """Prompt `phone` (2547XXXXXXXX) to pay. Returns Daraja's acceptance response."""
        token = self.get_access_token()
        shortcode = settings.MPESA_SHORTCODE
        timestamp = datetime.now(EAT).strftime('%Y%m%d%H%M%S')
        password = base64.b64encode(
            f'{shortcode}{settings.MPESA_PASSKEY}{timestamp}'.encode()).decode()
        data = self._send(
            requests.post, '/mpesa/stkpush/v1/processrequest',
            headers={'Authorization': f'Bearer {token}'},
            json={
                'BusinessShortCode': shortcode,
                'Password': password,
                'Timestamp': timestamp,
                'TransactionType': 'CustomerPayBillOnline',
                'Amount': amount,
                'PartyA': phone,
                'PartyB': shortcode,
                'PhoneNumber': phone,
                'CallBackURL': (f"{settings.MPESA_CALLBACK_URL.rstrip('/')}/"
                                f"{settings.MPESA_CALLBACK_TOKEN}/"),
                # Daraja limits these two to 12 and 13 characters.
                'AccountReference': account_reference[:12],
                'TransactionDesc': description[:13],
            },
        )
        if str(data.get('ResponseCode')) != '0' or not data.get('CheckoutRequestID'):
            raise DarajaError(data.get('ResponseDescription') or 'Daraja rejected the STK Push.')
        return data

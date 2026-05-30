"""
ewestpay — SDK oficial de ewestpay para Python
────────────────────────────────────────────────────────────────────────────────

Instalación:
    pip install ewestpay

Uso:
    import ewestpay
    import os

    ew = ewestpay.Client(os.environ['EWESTPAY_SECRET_KEY'])

    charge = ew.charges.create(
        token='tok_xxx',
        amount=10000,
        currency='CLP',
        description='Plan Premium Jun 2026',
        reference='ORD-2026-00123',
        customer_email='comprador@gmail.com',
        customer_name='Juan Pérez',
        ip=request.remote_addr,
    )
    print(charge['status'])  # 'APPROVED'
"""

from __future__ import annotations
import json
import urllib.request
import urllib.error
from typing import Optional

__version__ = '1.0.0'

_DEFAULT_LIVE = 'https://api.ewestpay.com'
_DEFAULT_TEST = 'https://sandbox.ewestpay.com'


# ── Excepciones tipadas ───────────────────────────────────────────────────────
class EwestpayError(Exception):
    def __init__(self, message: str, code: str, status_code: int, raw: dict = None, fields: list = None):
        super().__init__(message)
        self.code        = code
        self.status_code = status_code
        self.raw         = raw
        self.fields      = fields


class EwestpayAuthError(EwestpayError):       pass
class EwestpayValidationError(EwestpayError): pass
class EwestpayTokenError(EwestpayError):      pass


class EwestpayNetworkError(EwestpayError):
    def __init__(self, message: str):
        super().__init__(message, 'NETWORK_ERROR', 0)


# ── Validadores locales ───────────────────────────────────────────────────────
def _assert_str(val, field: str, min_len: int = 1):
    if not isinstance(val, str) or len(val.strip()) < min_len:
        raise EwestpayValidationError(
            f'"{field}" debe ser un string de al menos {min_len} carácter(es).',
            'VALIDATION_ERROR', 400
        )


def _assert_positive_int(val, field: str):
    if not isinstance(val, int) or isinstance(val, bool) or val <= 0:
        raise EwestpayValidationError(
            f'"{field}" debe ser un entero positivo (ej: 10000 para CLP $100).',
            'VALIDATION_ERROR', 400
        )


def _assert_currency(val):
    import re
    if not isinstance(val, str) or not re.fullmatch(r'[A-Z]{3}', val):
        raise EwestpayValidationError(
            '"currency" debe ser un código ISO 4217 de 3 letras mayúsculas (ej: CLP, USD).',
            'VALIDATION_ERROR', 400
        )


def _assert_email(val, field: str):
    import re
    if not isinstance(val, str) or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', val):
        raise EwestpayValidationError(
            f'"{field}" debe ser un email válido.',
            'VALIDATION_ERROR', 400
        )


# ── HTTP helper ───────────────────────────────────────────────────────────────
def _request(method: str, base_url: str, path: str, secret_key: str, body: dict) -> dict:
    url     = base_url.rstrip('/') + path
    payload = json.dumps(body).encode('utf-8')
    headers = {
        'Authorization': f'Bearer {secret_key}',
        'Content-Type':  'application/json',
        'Content-Length': str(len(payload)),
        'User-Agent':    f'ewestpay-python/{__version__}',
        'X-SDK-Version': __version__,
    }

    req = urllib.request.Request(url, data=payload, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode('utf-8'))
            return data
    except urllib.error.HTTPError as e:
        try:
            data = json.loads(e.read().decode('utf-8'))
        except Exception:
            data = {}

        code    = data.get('error', {}).get('code', 'API_ERROR')
        message = data.get('error', {}).get('message', f'HTTP {e.code}')
        fields  = data.get('error', {}).get('fields')

        if e.code == 401:
            raise EwestpayAuthError(message, code, e.code, data, fields)
        if e.code == 400 or code == 'VALIDATION_ERROR':
            raise EwestpayValidationError(message, code, e.code, data, fields)
        if 'TOKEN' in code:
            raise EwestpayTokenError(message, code, e.code, data, fields)
        raise EwestpayError(message, code, e.code, data, fields)
    except Exception as e:
        raise EwestpayNetworkError(f'Error de red: {e}')


# ── Charges resource ─────────────────────────────────────────────────────────
class ChargesResource:
    def __init__(self, client: 'Client'):
        self._client = client

    def create(
        self,
        *,
        token: str,
        amount: int,
        currency: str,
        description: str,
        reference: str,
        customer_email: str,
        customer_name: Optional[str] = None,
        customer_id: Optional[str]   = None,
        ip: Optional[str]            = None,
        metadata: Optional[dict]     = None,
    ) -> dict:
        """
        Crea un cobro usando un token generado por el SDK frontend.

        Args:
            token:          tok_xxx del SDK frontend (REQUERIDO)
            amount:         Monto en unidad mínima — CLP entero, USD cents (REQUERIDO)
            currency:       Código ISO 4217: 'CLP', 'USD', etc. (REQUERIDO)
            description:    Descripción del cobro (REQUERIDO)
            reference:      ID de orden del merchant — para reversas (REQUERIDO)
            customer_email: Email del pagador — para reversas (REQUERIDO)
            customer_name:  Nombre del pagador (muy recomendado para disputas)
            customer_id:    ID del usuario en tu sistema (opcional)
            ip:             IP del pagador — para defensa en disputas (recomendado)
            metadata:       Datos extra en dict JSON (opcional)

        Returns:
            dict con el charge object: id, status, amount, currency, etc.

        Raises:
            EwestpayValidationError: Campos inválidos o faltantes
            EwestpayAuthError:       sk_ inválida o merchant inactivo
            EwestpayTokenError:      Token inválido, ya usado, o modo incorrecto
            EwestpayNetworkError:    Error de conexión o timeout
        """
        # Validación local
        _assert_str(token, 'token', 4)
        if not token.startswith('tok_'):
            raise EwestpayValidationError('"token" debe comenzar con tok_.', 'VALIDATION_ERROR', 400)
        _assert_positive_int(amount, 'amount')
        _assert_currency(currency)
        _assert_str(description, 'description', 3)
        _assert_str(reference, 'reference', 1)
        _assert_email(customer_email, 'customer_email')
        if metadata is not None and not isinstance(metadata, dict):
            raise EwestpayValidationError('"metadata" debe ser un dict.', 'VALIDATION_ERROR', 400)

        body = {
            'token':         token,
            'amount':        amount,
            'currency':      currency.upper(),
            'description':   description,
            'reference':     reference,
            'customerEmail': customer_email,
        }
        if customer_name: body['customerName'] = customer_name
        if customer_id:   body['customerId']   = customer_id
        if ip:            body['ip']           = ip
        if metadata:      body['metadata']     = metadata

        return _request('POST', self._client._base_url, '/v1/charge', self._client._secret_key, body)


# ── Cliente principal ─────────────────────────────────────────────────────────
class Client:
    """
    Cliente principal del SDK de ewestpay.

    Args:
        secret_key: Clave secreta sk_live_xxx o sk_test_xxx
        base_url:   URL base del API (opcional, se deduce del prefijo de la clave)

    Example:
        ew = ewestpay.Client(os.environ['EWESTPAY_SECRET_KEY'])
        charge = ew.charges.create(token='tok_xxx', amount=10000, ...)
    """

    def __init__(self, secret_key: str, base_url: Optional[str] = None):
        if not secret_key:
            raise ValueError('[ewestpay] Debes proveer tu clave secreta: Client("sk_live_xxx")')
        if not secret_key.startswith('sk_test_') and not secret_key.startswith('sk_live_'):
            raise ValueError('[ewestpay] La clave debe comenzar con sk_test_ o sk_live_.')

        self._secret_key = secret_key
        self._is_test    = secret_key.startswith('sk_test_')
        self._base_url   = (base_url or (_DEFAULT_TEST if self._is_test else _DEFAULT_LIVE)).rstrip('/')
        self.charges     = ChargesResource(self)


# ── Importación directa desde el paquete ─────────────────────────────────────
# from ewestpay import Client  — o —  import ewestpay; ew = ewestpay.Client(...)

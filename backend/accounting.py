"""Adaptador del WS público con Contabilidad."""
import os

import httpx
from fastapi import HTTPException


def settings():
    values = {name: os.getenv('CONTABILIDAD_' + name, '').strip()
              for name in ('API_KEY', 'URL', 'AUXILIAR', 'CUENTA_DB', 'CUENTA_CR')}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise HTTPException(503, 'Falta configurar Contabilidad: ' + ', '.join(missing))
    try:
        for field in ('CUENTA_DB', 'CUENTA_CR', 'AUXILIAR'):
            values[field] = int(values[field])
            if not 0 < values[field] <= 2147483647:
                raise ValueError()
    except ValueError as exc:
        raise HTTPException(503, 'Código de cuenta o auxiliar inválido.') from exc
    if values['CUENTA_DB'] == values['CUENTA_CR']:
        raise HTTPException(503, 'Las cuentas de débito y crédito deben ser distintas.')
    return values


class Rejected(Exception):
    """El WS garantiza que no registró movimientos."""


def send(url, payload, api_key):
    try:
        response = httpx.post(url, json=payload, headers={'X-Api-Key': api_key}, timeout=10)
        if response.status_code in (400, 401):
            raise Rejected(f'Contabilidad rechazó el asiento (HTTP {response.status_code}). Revise las cuentas y la clave.')
        if response.status_code != 201:
            raise ValueError()
        identifier = response.json()['numeroAsiento']
        if type(identifier) is not int or identifier < 1:
            raise ValueError()
        return str(identifier)
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(502, 'Envío sin confirmar. No se reenviará: concilie con Contabilidad.') from exc

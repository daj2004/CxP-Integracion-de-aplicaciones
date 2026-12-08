import sqlite3
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.validators import validate_identity


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, 'DB_PATH', tmp_path / 'data' / 'test.sqlite3')
    monkeypatch.setattr(main, 'ADMIN_USER', 'operador-prueba')
    monkeypatch.setattr(main, 'ADMIN_PASSWORD', 'test-password')
    with TestClient(main.app) as client:
        response = client.post('/api/login', json={'username': main.ADMIN_USER, 'password': 'test-password'})
        client.headers['Authorization'] = 'Bearer ' + response.json()['access_token']
        yield client


def supplier(client):
    response = client.post('/api/proveedores', json={'nombre': 'Proveedor de prueba', 'tipo_persona': 'Juridica', 'identificacion': '101010632', 'estado': True})
    assert response.status_code == 201, response.text
    return response.json()['id']


def document(provider):
    return {'numero_documento': 'DOC-001', 'numero_factura': 'FAC-001', 'fecha_documento': '2026-01-01', 'monto': '1250.35', 'proveedor_id': provider, 'estado': False}


def test_identity_checks():
    assert validate_identity('001-1391820-5', 'Fisica') == '00113918205'
    assert validate_identity('101010632', 'Juridica') == '101010632'
    for value, kind in [('00113918204', 'Fisica'), ('101010633', 'Juridica'), ('000000000', 'Juridica'), ('101x010632', 'Juridica')]:
        with pytest.raises(ValueError):
            validate_identity(value, kind)


def test_three_tables_and_auth(client):
    with sqlite3.connect(main.DB_PATH) as db:
        assert {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")} == {'conceptos', 'proveedores', 'documentos', 'envios'}
    assert client.get('/api/proveedores', headers={'Authorization': 'Bearer invalid'}).status_code == 401
    assert client.post('/api/login', json={'username': 'admin', 'password': 'test-password'}).status_code == 401


def test_balance_payment_filters_and_delete(client):
    provider = supplier(client)
    body = document(provider)
    response = client.post('/api/documentos', json=body)
    assert response.status_code == 201, response.text
    row = response.json()
    assert row['estado'] is False
    assert Decimal(client.get('/api/proveedores').json()[0]['balance']) == Decimal('1250.35')
    assert client.post('/api/documentos', json=body).status_code == 409
    assert len(client.get('/api/documentos?desde=2026-01-01&hasta=2026-01-01&estado=false').json()) == 1
    assert client.get('/api/documentos?desde=2026-01-02').json() == []
    assert client.get('/api/documentos?desde=2026-02-01&hasta=2026-01-01').status_code == 422
    body['estado'] = True
    paid = client.put(f'/api/documentos/{row["id"]}', json=body)
    assert paid.status_code == 200
    assert paid.json()['fecha_registro'] == row['fecha_registro']
    assert client.get('/api/proveedores').json()[0]['balance'] == '0.00'
    assert client.delete(f'/api/documentos/{row["id"]}').status_code == 409
    assert client.delete(f'/api/proveedores/{provider}').status_code == 409
    # Un proveedor sin pagos puede eliminarse junto con sus facturas pendientes.
    assert client.put(f'/api/documentos/{row["id"]}', json={**body, 'estado': False}).status_code == 200
    assert client.delete(f'/api/proveedores/{provider}').status_code == 204
    assert client.get('/api/documentos').json() == []


def test_invalid_input_and_inactive_supplier(client):
    provider = supplier(client)
    body = document(provider)
    for change in [{'monto': '0'}, {'monto': '1.001'}, {'estado': 'Pendiente'}, {'fecha_documento': '2999-01-01'}, {'proveedor_id': 999}]:
        assert client.post('/api/documentos', json={**body, **change}).status_code in (404, 422)
    assert client.post('/api/proveedores', json={'nombre':'X','tipo_persona':'Juridica','identificacion':'101010633'}).status_code == 422
    assert client.put(f'/api/proveedores/{provider}', json={'nombre':'X','tipo_persona':'Juridica','identificacion':'101010632','estado':False}).status_code == 200
    assert client.post('/api/documentos', json=body).status_code == 422


def test_concepts_and_references(client):
    concept = client.post('/api/conceptos', json={'descripcion':'Servicios', 'estado':True})
    assert concept.status_code == 201
    key = concept.json()['id']
    assert client.post('/api/conceptos', json={'descripcion':'Servicios'}).status_code == 409
    body = {**document(supplier(client)), 'concepto_id': key, 'descripcion': 'Material de oficina', 'cantidad': 5}
    assert client.post('/api/documentos', json={**body, 'cantidad': 0}).status_code == 422
    created = client.post('/api/documentos', json={**body, 'estado': True})
    assert created.status_code == 201
    doc_id = created.json()['id']
    row = client.get('/api/documentos', params={'q': 'Material de oficina'}).json()[0]
    assert (row['descripcion'], row['cantidad']) == ('Material de oficina', 5)
    assert client.delete(f'/api/conceptos/{key}').status_code == 409
    assert client.put(f'/api/documentos/{doc_id}', json=body).status_code == 200
    assert client.delete(f'/api/conceptos/{key}').status_code == 204
    assert client.get('/api/documentos').json() == []



def test_accounting_retry(client, monkeypatch):
    assert client.get('/api/contabilidad').json() == []
    body = document(supplier(client))
    key = client.post('/api/documentos', json=body).json()['id']
    path = f'/api/contabilidad/{key}'
    assert client.post(path).status_code == 409
    body['estado'] = True
    assert client.put(f'/api/documentos/{key}', json=body).status_code == 200
    for name, value in dict(API_KEY='prueba', URL='https://example.invalid', AUXILIAR='6', CUENTA_DB='82', CUENTA_CR='4').items():
        monkeypatch.setenv('CONTABILIDAD_' + name, value)
    calls = []

    def send(url, payload, clave):
        calls.append((payload, clave))
        if len(calls) == 1:
            raise main.HTTPException(502, 'Sin confirmación')
        return 'A-123'

    monkeypatch.setattr(main.accounting, 'send', send)
    assert client.post(path).status_code == 502
    assert client.put(f'/api/documentos/{key}', json=body).status_code == 409
    assert client.post(path).status_code == 409
    assert len(calls) == 1
    assert [m['monto'] for m in calls[0][0]['movimientos']] == [1250.35] * 2

def test_recepcion_y_envio(client, monkeypatch):
    path = '/api/v1/public/documentos-por-pagar'
    data = document(supplier(client))
    monkeypatch.setenv('CXP_RECEPCION_KEY', 'emisor')
    assert client.post(path, json=data).status_code == 401
    headers = {'X-Api-Key': 'emisor'}
    res = client.post(path, headers=headers, json=data)
    assert res.status_code == 201
    assert client.get(path).status_code == 401
    assert [row['id'] for row in client.get(path, headers=headers, params={'estado': False}).json()] == [res.json()['id']]
    assert client.get(path, headers=headers, params={'estado': True}).json() == []
    assert client.post(path, headers=headers, json=data).status_code == 409
    key = res.json()['id']
    data['estado'] = True
    assert client.put(f'/api/documentos/{key}', json=data).status_code == 200
    for field, value in dict(URL='https://example.invalid', API_KEY='ws-test', AUXILIAR='6', CUENTA_DB='6', CUENTA_CR='4').items():
        monkeypatch.setenv('CONTABILIDAD_' + field, value)
    def post(url, json, headers, timeout):
        assert headers == {'X-Api-Key': 'ws-test'}
        assert json['sistemaAuxiliarId'] == 6
        assert json['movimientos'] == [
            {'cuentaContableId':6, 'tipoMovimiento':'DB', 'monto':1250.35},
            {'cuentaContableId':4, 'tipoMovimiento':'CR', 'monto':1250.35}]
        return main.accounting.httpx.Response(201, json={'numeroAsiento':123})
    monkeypatch.setattr(main.accounting.httpx, 'post', post)
    assert client.post(f'/api/contabilidad/{key}').json() == {'id_asiento':'123'}

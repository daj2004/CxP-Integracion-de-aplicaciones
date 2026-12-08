import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager, contextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path
from backend import accounting
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

from backend.validators import validate_identity

DATABASE_URL = os.getenv('DATABASE_URL', '').strip()
DB_PATH = Path(os.getenv('DATABASE_PATH') or Path(__file__).parent / 'data' / 'operativa.sqlite3')
SECRET = os.getenv('AUTH_SECRET', '') or secrets.token_hex(32)
ADMIN_USER = os.getenv('ADMIN_USER', '').strip()
ADMIN_PASSWORD = os.getenv('ADMIN_PASSWORD', '')


class PostgresConnection:
    def __init__(self, db):
        self.db = db

    def execute(self, sql, params=()):
        if sql == 'BEGIN IMMEDIATE':
            # Serializa la edición y el inicio de un envío, igual que en SQLite.
            return self.db.execute('SELECT pg_advisory_xact_lock(416708)')
        sql = sql.replace('?', '%s')
        if isinstance(params, dict):
            sql = re.sub(r':(desde|hasta|proveedor_id)\b', r'%(\1)s', sql)
        else:
            params = tuple(int(value) if isinstance(value, bool) else value for value in params)
        return self.db.execute(sql, params)

    def executescript(self, sql):
        schema = (sql.replace('id INTEGER PRIMARY KEY,', 'id SERIAL PRIMARY KEY,')
                  .replace('estado BOOLEAN', 'estado SMALLINT')
                  .replace('monto_centavos INTEGER', 'monto_centavos BIGINT'))
        self.execute('BEGIN IMMEDIATE')
        for statement in schema.split(';'):
            if statement.strip():
                self.db.execute(statement)


@contextmanager
def connection():
    if DATABASE_URL:
        import psycopg
        from psycopg.rows import dict_row

        try:
            with psycopg.connect(DATABASE_URL, row_factory=dict_row, connect_timeout=10) as db:
                yield PostgresConnection(db)
        except psycopg.IntegrityError as exc:
            raise HTTPException(409, 'Registro duplicado o vinculado a documentos existentes.') from exc
        return
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    try:
        yield db
        db.commit()
    except sqlite3.IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, 'Registro duplicado o vinculado a documentos existentes.') from exc
    finally:
        db.close()


def initialize(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS conceptos (
            id INTEGER PRIMARY KEY, descripcion TEXT NOT NULL UNIQUE,
            estado BOOLEAN NOT NULL CHECK(estado IN (0,1)));
        CREATE TABLE IF NOT EXISTS proveedores (
            id INTEGER PRIMARY KEY, nombre TEXT NOT NULL,
            tipo_persona TEXT NOT NULL CHECK(tipo_persona IN ('Fisica','Juridica')),
            identificacion TEXT NOT NULL UNIQUE,
            estado BOOLEAN NOT NULL CHECK(estado IN (0,1)));
        CREATE TABLE IF NOT EXISTS documentos (
            id INTEGER PRIMARY KEY, numero_documento TEXT NOT NULL UNIQUE,
            numero_factura TEXT NOT NULL, fecha_documento TEXT NOT NULL,
            monto_centavos INTEGER NOT NULL CHECK(monto_centavos > 0),
            fecha_registro TEXT NOT NULL, proveedor_id INTEGER NOT NULL REFERENCES proveedores(id),
            concepto_id INTEGER REFERENCES conceptos(id),
            estado BOOLEAN NOT NULL CHECK(estado IN (0,1)),
            UNIQUE(proveedor_id, numero_factura));
        CREATE TABLE IF NOT EXISTS envios (
            documento_id INTEGER PRIMARY KEY REFERENCES documentos(id),
            clave TEXT NOT NULL UNIQUE, destino TEXT NOT NULL,
            payload TEXT NOT NULL, id_asiento TEXT);
    ''')


def migrate_documents(db):
    db.execute('BEGIN IMMEDIATE')
    columns = {column[0] for column in db.execute('SELECT * FROM documentos WHERE 1=0').description}
    if 'descripcion' not in columns:
        db.execute('ALTER TABLE documentos ADD COLUMN descripcion TEXT')
    if 'cantidad' not in columns:
        db.execute('ALTER TABLE documentos ADD COLUMN cantidad INTEGER CHECK(cantidad > 0)')


@asynccontextmanager
async def lifespan(app):
    if not ADMIN_USER or not ADMIN_PASSWORD:
        raise RuntimeError('Define ADMIN_USER y ADMIN_PASSWORD antes de iniciar el backend.')
    if not DATABASE_URL:
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connection() as db:
        initialize(db)
        migrate_documents(db)
    yield


app = FastAPI(title='Cuentas por pagar', version='1.0.0', lifespan=lifespan)
security = HTTPBearer(auto_error=False)


def authenticate(credentials: HTTPAuthorizationCredentials | None = Depends(security)):
    try:
        payload, signature = credentials.credentials.split('.')
        expected = hmac.new(SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise ValueError()
        data = json.loads(base64.urlsafe_b64decode(payload))
        if data['exp'] < time.time() or data['sub'] != ADMIN_USER:
            raise ValueError()
    except (AttributeError, ValueError, KeyError, TypeError):
        raise HTTPException(401, 'Sesión inválida o vencida.')
    return data['sub']


class Login(BaseModel):
    username: str
    password: str


class Session(BaseModel):
    access_token: str
    token_type: Literal['bearer']
    demo: bool


@app.post('/api/login', response_model=Session)
def login(body: Login):
    if not ADMIN_USER or not ADMIN_PASSWORD or not (hmac.compare_digest(body.username.strip().casefold().encode(), ADMIN_USER.casefold().encode()) and hmac.compare_digest(body.password.encode(), ADMIN_PASSWORD.encode())):
        raise HTTPException(401, 'Usuario o contraseña incorrectos.')
    payload = base64.urlsafe_b64encode(json.dumps({'sub': ADMIN_USER, 'exp': int(time.time()) + 3600}).encode()).decode()
    signature = hmac.new(SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return {'access_token': f'{payload}.{signature}', 'token_type': 'bearer', 'demo': False}


class Input(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra='forbid')


class Concept(Input):
    descripcion: str = Field(min_length=1, max_length=150)
    estado: StrictBool = True


class Supplier(Input):
    nombre: str = Field(min_length=1, max_length=150)
    tipo_persona: Literal['Fisica', 'Juridica']
    identificacion: str
    estado: StrictBool = True

    @model_validator(mode='after')
    def validate_id(self):
        self.identificacion = validate_identity(self.identificacion, self.tipo_persona)
        return self


class Document(Input):
    numero_documento: str = Field(min_length=1, max_length=50)
    numero_factura: str = Field(min_length=1, max_length=50)
    fecha_documento: date
    descripcion: str | None = Field(default=None, max_length=500)
    cantidad: int | None = Field(default=None, gt=0, le=2147483647)
    monto: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    proveedor_id: int = Field(gt=0)
    concepto_id: int | None = Field(default=None, gt=0)
    estado: StrictBool = False

    @field_validator('fecha_documento')
    @classmethod
    def valid_date(cls, value):
        if value > date.today():
            raise ValueError('La fecha no puede estar en el futuro.')
        return value


class ConceptRecord(BaseModel):
    id: int
    descripcion: str
    estado: bool


class SupplierRecord(BaseModel):
    id: int
    nombre: str
    tipo_persona: Literal['Fisica', 'Juridica']
    identificacion: str
    estado: bool
    balance: str


class DocumentRecord(BaseModel):
    id: int
    numero_documento: str
    numero_factura: str
    fecha_documento: date
    fecha_registro: date
    descripcion: str | None = None
    cantidad: int | None = None
    monto: str
    proveedor_id: int
    proveedor: str
    concepto_id: int | None
    concepto: str | None
    estado: bool


class BalanceRecord(BaseModel):
    id: int
    nombre: str
    estado: bool
    documentos: int
    pendientes: int
    balance: str
    pagado: str


def record(row):
    result = dict(row)
    result['estado'] = bool(result['estado'])
    for source, target in [('monto_centavos', 'monto'), ('balance_centavos', 'balance'), ('pagado_centavos', 'pagado')]:
        if source in result:
            result[target] = f'{Decimal(result.pop(source)) / 100:.2f}'
    return result


def require_row(db, table, key):
    row = db.execute(f'SELECT * FROM {table} WHERE id=?', (key,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Registro no encontrado.')
    return row


def save(table, data, key=None):
    with connection() as db:
        if key is not None:
            require_row(db, table, key)
            db.execute(f'UPDATE {table} SET ' + ','.join(f'{c}=?' for c in data) + ' WHERE id=?', [*data.values(), key])
        else:
            key = db.execute(f'INSERT INTO {table} ({",".join(data)}) VALUES ({",".join("?" for _ in data)}) RETURNING id', list(data.values())).fetchone()['id']
        return record(require_row(db, table, key))


@app.get('/api/conceptos', response_model=list[ConceptRecord], dependencies=[Depends(authenticate)])
def concepts():
    with connection() as db:
        return [record(r) for r in db.execute('SELECT * FROM conceptos ORDER BY id DESC')]


@app.post('/api/conceptos', status_code=201, dependencies=[Depends(authenticate)])
def create_concept(body: Concept):
    return save('conceptos', body.model_dump())


@app.put('/api/conceptos/{key}', dependencies=[Depends(authenticate)])
def update_concept(key: int, body: Concept):
    return save('conceptos', body.model_dump(), key)


@app.get('/api/proveedores', response_model=list[SupplierRecord], dependencies=[Depends(authenticate)])
def suppliers():
    with connection() as db:
        return [record(r) for r in db.execute('''SELECT p.*, COALESCE(SUM(CASE WHEN d.estado=0 THEN d.monto_centavos ELSE 0 END),0) balance_centavos
            FROM proveedores p LEFT JOIN documentos d ON d.proveedor_id=p.id GROUP BY p.id ORDER BY p.nombre''')]


@app.post('/api/proveedores', status_code=201, dependencies=[Depends(authenticate)])
def create_supplier(body: Supplier):
    return save('proveedores', body.model_dump())


@app.put('/api/proveedores/{key}', dependencies=[Depends(authenticate)])
def update_supplier(key: int, body: Supplier):
    return save('proveedores', body.model_dump(), key)


@app.get('/api/documentos', response_model=list[DocumentRecord], dependencies=[Depends(authenticate)])
def documents(proveedor_id: int | None = None, desde: date | None = None, hasta: date | None = None, estado: bool | None = None, q: str = Query(default='', max_length=100)):
    validate_date_range(desde, hasta)
    clauses, params = [], []
    for condition, value in [('d.proveedor_id=?', proveedor_id), ('d.fecha_documento>=?', desde), ('d.fecha_documento<=?', hasta), ('d.estado=?', estado)]:
        if value is not None:
            clauses.append(condition)
            params.append(value.isoformat() if isinstance(value, date) else value)
    if q:
        clauses.append('(d.numero_documento LIKE ? OR d.numero_factura LIKE ? OR p.nombre LIKE ? OR d.descripcion LIKE ?)')
        params.extend([f'%{q}%'] * 4)
    sql = 'SELECT d.*, p.nombre proveedor, c.descripcion concepto FROM documentos d JOIN proveedores p ON p.id=d.proveedor_id LEFT JOIN conceptos c ON c.id=d.concepto_id'
    with connection() as db:
        rows = db.execute(sql + (' WHERE ' + ' AND '.join(clauses) if clauses else '') + ' ORDER BY d.fecha_documento DESC, d.id DESC', params)
        return [record(r) for r in rows]


def validate_date_range(desde, hasta):
    if desde and hasta and desde > hasta:
        raise HTTPException(422, 'La fecha inicial no puede ser posterior a la final.')


@app.get('/api/balances', response_model=list[BalanceRecord], dependencies=[Depends(authenticate)])
def balances(proveedor_id: int | None = None, desde: date | None = None, hasta: date | None = None):
    validate_date_range(desde, hasta)
    params = {
        'proveedor_id': proveedor_id,
        'desde': desde.isoformat() if desde else None,
        'hasta': hasta.isoformat() if hasta else None,
    }
    with connection() as db:
        rows = db.execute('''
            SELECT p.id, p.nombre, p.estado, COUNT(d.id) documentos,
                   COUNT(CASE WHEN d.estado = 0 THEN 1 END) pendientes,
                   COALESCE(SUM(CASE WHEN d.estado = 0 THEN d.monto_centavos END), 0) balance_centavos,
                   COALESCE(SUM(CASE WHEN d.estado = 1 THEN d.monto_centavos END), 0) pagado_centavos
            FROM proveedores p
            LEFT JOIN documentos d ON d.proveedor_id = p.id
                AND (CAST(:desde AS TEXT) IS NULL OR d.fecha_documento >= :desde)
                AND (CAST(:hasta AS TEXT) IS NULL OR d.fecha_documento <= :hasta)
            WHERE CAST(:proveedor_id AS INTEGER) IS NULL OR p.id = :proveedor_id
            GROUP BY p.id
            ORDER BY p.nombre, p.id
        ''', params)
        return [record(row) for row in rows]


def save_document(body, key=None):
    exclude = {'monto'}
    if key is not None:
        exclude.update({'descripcion', 'cantidad'} - body.model_fields_set)
    data = body.model_dump(exclude=exclude)
    data['fecha_documento'] = body.fecha_documento.isoformat()
    data['monto_centavos'] = int(body.monto * 100)
    with connection() as db:
        db.execute('BEGIN IMMEDIATE')
        if key is not None and db.execute('SELECT 1 FROM envios WHERE documento_id=?', (key,)).fetchone():
            raise HTTPException(409, 'No puede modificar un pago con envío contable iniciado.')
        old = require_row(db, 'documentos', key) if key is not None else None
        for table, field in [('proveedores', 'proveedor_id'), ('conceptos', 'concepto_id')]:
            if data[field] is not None:
                related = require_row(db, table, data[field])
                if not related['estado'] and (old is None or old[field] != data[field]):
                    raise HTTPException(422, 'Seleccione un proveedor/concepto activo.')
        if old is None:
            data['fecha_registro'] = date.today().isoformat()
            key = db.execute(f'INSERT INTO documentos ({",".join(data)}) VALUES ({",".join("?" for _ in data)}) RETURNING id', list(data.values())).fetchone()['id']
        else:
            db.execute('UPDATE documentos SET ' + ','.join(f'{c}=?' for c in data) + ' WHERE id=?', [*data.values(), key])
        return record(require_row(db, 'documentos', key))


@app.post('/api/documentos', status_code=201, dependencies=[Depends(authenticate)])
def create_document(body: Document):
    return save_document(body)


@app.put('/api/documentos/{key}', dependencies=[Depends(authenticate)])
def update_document(key: int, body: Document):
    return save_document(body, key)


@app.delete('/api/{resource}/{key}', status_code=204, dependencies=[Depends(authenticate)])
def delete(resource: Literal['conceptos', 'proveedores', 'documentos'], key: int):
    with connection() as db:
        db.execute('BEGIN IMMEDIATE')
        row = require_row(db, resource, key)
        if resource == 'documentos':
            if row['estado']:
                raise HTTPException(409, 'No se puede eliminar una factura pagada.')
        else:
            field = 'proveedor_id' if resource == 'proveedores' else 'concepto_id'
            if db.execute(f'SELECT 1 FROM documentos WHERE {field}=? AND estado=1 LIMIT 1', (key,)).fetchone():
                raise HTTPException(409, 'El registro tiene facturas pagadas y no se puede eliminar.')
            db.execute(f'DELETE FROM documentos WHERE {field}=? AND estado=0', (key,))
        db.execute(f'DELETE FROM {resource} WHERE id=?', (key,))


@app.get('/api/contabilidad', dependencies=[Depends(authenticate)])
def accounting_rows(desde: date | None = None, hasta: date | None = None):
    validate_date_range(desde, hasta)
    with connection() as db:
        rows = db.execute('''
            SELECT d.id, 'Pago factura ' || d.numero_factura AS descripcion,
                   d.fecha_documento, d.monto_centavos, e.id_asiento,
                   e.documento_id IS NOT NULL AS iniciado
            FROM documentos d LEFT JOIN envios e ON e.documento_id=d.id
            WHERE d.estado=1 AND d.fecha_documento BETWEEN ? AND ?
            ORDER BY d.fecha_documento, d.id
        ''', (str(desde or date.min), str(hasta or date.max)))
        return [dict(r, monto=f"{Decimal(r['monto_centavos']) / 100:.2f}") for r in rows]


@app.post('/api/contabilidad/{key}', dependencies=[Depends(authenticate)])
def contabilizar(key: int):
    with connection() as db:
        db.execute('BEGIN IMMEDIATE')
        doc = require_row(db, 'documentos', key)
        if not doc['estado']:
            raise HTTPException(409, 'Solo se contabilizan documentos pagados.')
        envio = db.execute('SELECT * FROM envios WHERE documento_id=?', (key,)).fetchone()
        if envio and envio['id_asiento']:
            return {'id_asiento': envio['id_asiento']}
        if envio:
            raise HTTPException(409, 'Envío ya iniciado. Concilie con Contabilidad antes de cualquier reenvío.')
        config = accounting.settings()
        clave = secrets.token_hex(16)
        amount = doc['monto_centavos'] / 100
        payload = {
            'sistemaAuxiliarId': config['AUXILIAR'],
            'descripcion': f"Pago factura {doc['numero_factura']} [CxP {key}-{clave}]",
            'fechaAsiento': doc['fecha_documento'],
            'movimientos': [
                {'cuentaContableId': config['CUENTA_DB'], 'tipoMovimiento': 'DB', 'monto': amount},
                {'cuentaContableId': config['CUENTA_CR'], 'tipoMovimiento': 'CR', 'monto': amount},
            ],
        }
        db.execute('INSERT INTO envios VALUES (?, ?, ?, ?, NULL)',
                   (key, clave, config['URL'], json.dumps(payload)))
    try:
        identifier = accounting.send(config['URL'], payload, config['API_KEY'])
    except accounting.Rejected as exc:
        with connection() as db:
            db.execute('DELETE FROM envios WHERE clave=? AND id_asiento IS NULL', (clave,))
        raise HTTPException(502, str(exc)) from exc
    with connection() as db:
        db.execute('UPDATE envios SET id_asiento=? WHERE documento_id=? AND id_asiento IS NULL',
                   (identifier, key))
        saved = db.execute('SELECT id_asiento FROM envios WHERE documento_id=?', (key,)).fetchone()['id_asiento']
        if saved != identifier:
            raise HTTPException(409, 'Contabilidad devolvió dos identificadores para el mismo pago. Conciliar.')
    return {'id_asiento': saved}


class DocumentoRecibido(Document):
    estado: Literal[False] = False


def autenticar_emisor(x_api_key: str = Header(default='')):
    expected = os.getenv('CXP_RECEPCION_KEY', '')
    if not expected or not secrets.compare_digest(expected.encode(), x_api_key.encode()):
        raise HTTPException(401, 'Clave de recepción inválida.')


@app.post('/api/v1/public/documentos-por-pagar', status_code=201, dependencies=[Depends(autenticar_emisor)])
def recibir_documento(body: DocumentoRecibido):
    return save_document(body)


@app.get('/api/v1/public/documentos-por-pagar', response_model=list[DocumentRecord],
         dependencies=[Depends(autenticar_emisor)])
def consultar_documentos(
    proveedor_id: int | None = Query(default=None, gt=0),
    desde: date | None = None,
    hasta: date | None = None,
    estado: bool | None = None,
    q: str = Query(default='', max_length=100),
):
    return documents(proveedor_id=proveedor_id, desde=desde, hasta=hasta, estado=estado, q=q)


@app.get('/healthz', include_in_schema=False)
def healthcheck():
    return {'status': 'ok'}


# En el contenedor, la interfaz y la API comparten el mismo dominio.
frontend_dist = Path(__file__).resolve().parent.parent / 'frontend' / 'dist'
if frontend_dist.is_dir():
    from fastapi.staticfiles import StaticFiles

    app.mount('/', StaticFiles(directory=frontend_dist, html=True), name='frontend')

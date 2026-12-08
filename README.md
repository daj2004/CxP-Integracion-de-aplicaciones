# Cuentas por pagar

Aplicación local basada en las diapositivas 2–5 de la presentación: Python/FastAPI, SQLite y React con Tailwind CSS. Interfaz en español y moneda DOP.

## Inicio en Windows

Requisitos: Python 3.11 o superior y Node.js 20.19+ (o 22.12+).

Desde la carpeta raíz, en PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
Copy-Item .env.example .env
```

Completa `ADMIN_USER` y `ADMIN_PASSWORD` en el archivo local `.env`. Ninguno tiene valor predeterminado. También puedes definir ambas variables directamente en PowerShell en lugar de usar el archivo.

```powershell
cd frontend
npm install
cd ..
.\iniciar.ps1
```

Abre http://127.0.0.1:5173 e ingresa las credenciales configuradas. La API local se documenta en http://127.0.0.1:8000/docs y expone su contrato en http://127.0.0.1:8000/openapi.json.

La base operativa se crea vacía en `backend/data/operativa.sqlite3` y conserva los cambios al reiniciar. Para utilizar otra base existente, define `DATABASE_PATH`.

### Envío a contabilidad

En **Envío a contabilidad**, el rango inclusivo usa la fecha del documento (el sistema no registra una fecha de pago separada). Contabilizar envía un asiento por documento marcado pagado sin asiento confirmado. No modifica el balance ni marca facturas como pagadas.

El [WS de Contabilidad](https://api-contabilidad-jsamuel01.azurewebsites.net/swagger/index.html) recibe `POST /api/v1/public/entradas-contables/lote` con `X-Api-Key`. Configura las variables del backend según [.env.example](./.env.example). Catálogo consultado: auxiliar 6 Cuentas por Pagar, débito 6 Cuentas por Pagar, crédito 4 Banco Popular. El mapeo aplica a pagos desde esa cuenta. Un HTTP 201 devuelve `numeroAsiento`. El WS no documenta idempotencia: si se pierde la respuesta, CxP bloquea el reenvío. Para conciliar, consultar `GET /api/v1/public/entradas-contables` por auxiliar y fecha y comparar la referencia única de la descripción, importes y cuentas con el envío local.

### Recibir documentos desde otras aplicaciones

Publicar el backend de CxP por HTTPS. El emisor usa **la URL de CxP**, no la de Contabilidad: `POST /api/v1/public/documentos-por-pagar`, cabeceras `Content-Type: application/json` y `X-Api-Key` con la clave independiente `CXP_RECEPCION_KEY`. No compartir el archivo de configuración. Ejemplo de cuerpo (sustituir el proveedor por su ID existente y activo en CxP):

```json
{"numero_documento":"COM-123","numero_factura":"F-456","fecha_documento":"2026-12-08","monto":"1500.00","proveedor_id":1}
```

Un 201 devuelve el documento pendiente y su ID; aparece en Documentos por pagar. Un 409 indica un número de documento o factura del proveedor ya registrado; no crear otro número al reintentar. Un proveedor inexistente produce 404 y los datos inválidos, 422. Recibir la factura no la paga ni genera un asiento.

Consultar con `GET /api/v1/public/documentos-por-pagar` y la misma cabecera `X-Api-Key`. Filtros opcionales: `proveedor_id`, `desde`, `hasta`, `estado=false` (pendiente) o `estado=true` (pagado), y `q` (número de documento, factura o nombre del proveedor). La clave compartida da acceso de lectura a todos los documentos; entregarla solo a sistemas autorizados para esa consulta.

### Despliegue en la nube

Construir la imagen desde el [Dockerfile](./Dockerfile) en la raíz del repo. La imagen sirve la interfaz en `/`, Swagger en `/docs` y la comprobación de salud en `/healthz`. El puerto es 8000 por defecto; el proveedor puede definir `PORT`.

Montar almacenamiento persistente en `/data` y ejecutar una sola instancia para conservar SQLite al redeplegar. Configurar `ADMIN_USER`, `ADMIN_PASSWORD`, `AUTH_SECRET`, `CXP_RECEPCION_KEY` y las variables `CONTABILIDAD_*` como secretos/variables del servicio, no en el repositorio. Publicar con HTTPS y usar el dominio resultante como base de la ruta de recepción.

El diagrama muestra CxP → Contabilidad (WS Asiento Contable). Contabilidad, no CxP, consume WS Monedas de los servicios públicos.


Para arrancar el backend por separado, usa `.\.venv\Scripts\python.exe -m uvicorn backend.main:app --env-file .env --host 127.0.0.1 --port 8000`. Si exportaste las variables directamente, omite `--env-file .env`.

## Funcionalidad

- Conceptos: identificador automático, descripción y estado booleano; alta, consulta, edición y eliminación.
- Proveedores: identificador, nombre, tipo de persona, cédula/RNC, balance y estado booleano; alta, consulta, edición y eliminación.
- Documentos: número de documento, factura, fecha del documento, monto, fecha de registro automática, proveedor y estado booleano. Concepto de pago opcional para relacionar el catálogo.
- Documentos: búsqueda por texto, proveedor, fechas y estado, con el pendiente total de los resultados.
- Consulta de balances: resumen por proveedor y rango inclusivo de fechas del documento. Muestra cantidad de documentos, pendientes, monto pagado y saldo pendiente. «Pagado» se basa en el estado actual del documento, no en una fecha de pago.
- Acceso con administrador configurado por variables de entorno y sesiones firmadas de una hora; todas las operaciones de datos requieren autenticación.

## Modelo y reglas

Exactamente tres tablas: `conceptos`, `proveedores` y `documentos`. Los estados de conceptos/proveedores usan `true = activo`; los documentos usan `false = pendiente` y `true = pagado`. SQLite los almacena como 0/1 con restricciones; la API devuelve booleanos.

El balance se **calcula** desde los documentos pendientes; no es un campo editable ni una columna duplicada. Cambiar el monto, proveedor, estado o eliminar un documento actualiza el saldo automáticamente. El dinero se almacena como enteros en centavos y la API entrega cadenas decimales. No se admiten montos negativos, cero, más de dos decimales ni fechas futuras. La fecha de registro no se modifica al editar.

La cédula de persona física requiere 11 dígitos y verificación módulo 10; el RNC de persona jurídica requiere 9 dígitos y verificación módulo 11. Se normalizan guiones y espacios. Esto valida la estructura matemática, **no confirma la existencia ni la situación fiscal en JCE/DGII**; no incluye excepciones históricas del registro. La identificación es única.

El número de documento es único y una factura no se puede repetir para el mismo proveedor. Se impide eliminar proveedores o conceptos vinculados a documentos; pueden desactivarse. Los registros inactivos no se pueden asignar a documentos nuevos. Es posible editar documentos existentes que los referencien.

## Arquitectura

- Modelo/persistencia: SQLite y validaciones de Pydantic en [backend/main.py](backend/main.py); validador fiscal separado en [backend/validators.py](backend/validators.py).
- Controlador: rutas FastAPI bajo `/api`, con validación y autenticación.
- Vista: componentes React en [frontend/src/main.jsx](frontend/src/main.jsx) y [frontend/src/Balances.jsx](frontend/src/Balances.jsx), con estilos Tailwind. Vite reenvía `/api` al backend sin requerir CORS abierto.

## Conectar la API definitiva

Por defecto Vite reenvía `/api` a `http://127.0.0.1:8000`. En desarrollo o vista previa, configura `CXP_API_TARGET` en el entorno o en `frontend/.env` si la API definitiva ofrece el mismo contrato. En producción configura el proxy del servidor web para enrutar `/api`. Si las rutas, campos o autenticación son distintos, adapta la API local al servicio definitivo y conserva su contrato hacia React. No coloques credenciales de la API externa en el frontend.

## Verificación

```powershell
python -m pytest backend -q
cd frontend
npm run build
```

Las pruebas cubren validaciones, autenticación con un usuario elegido, referencias, estados, filtros, balances y envío de asientos. `npm run build` genera el frontend en `frontend/dist`; `npm run preview` permite revisarlo con el backend activo.

## Alcance de la integración

El título menciona una interfaz con Contabilidad, pero las diapositivas no describen asientos, plan de cuentas, envío de datos ni contrato de integración. Esta versión permite gestionar los documentos pendientes o pagados, pero no contabiliza ni envía asientos. `AUTH_SECRET` permite conservar sesiones entre reinicios; si se omite, reiniciar invalida todas las sesiones.

Esta entrega se ejecuta por defecto solo en la máquina local.

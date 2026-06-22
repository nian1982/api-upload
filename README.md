# Upload API

API REST desacoplada para subir archivos vía SFTP con progreso en tiempo real.
Usa los módulos `solid/` sin modificarlos (Clean Code + SOLID).

---

## Índice

- [Arquitectura general](#arquitectura-general)
- [Módulos de solid que usa la API](#módulos-de-solid-que-usa-la-api)
- [Flujo de cada operación](#flujo-de-cada-operación)
- [Sync vs Async](#sync-vs-async)
- [Requisitos](#requisitos)
- [Ejecutar API](#ejecutar-api)
- [Ejecutar frontend](#ejecutar-frontend)
- [Endpoints](#endpoints)
- [Probar con curl](#probar-con-curl)
- [Probar con el frontend](#probar-con-el-frontend)
- [Estructura del proyecto](#estructura-del-proyecto)
- [Variables de entorno](#variables-de-entorno)
- [Dependencias](#dependencias)

---

## Arquitectura general

```
┌──────────────┐     HTTP/WS       ┌──────────────────┐
│  upload_front│ ──────────────→   │   upload_api     │
│  (estático)  │ ←──────────────   │   (FastAPI)      │
│  puerto 3000 │                   │   puerto 8000    │
└──────────────┘                   └────────┬─────────┘
                                            │
                          ┌─────────────────┼─────────────────┐
                          │                 │                 │
                          ▼                 ▼                 ▼
                   ┌───────────┐    ┌──────────────┐    ┌──────────┐
                   │  solid/   │    │   solid/ws   │    │  Redis   │
                   │  sftp/    │    │  .publisher  │    │ (estado) │
                   │           │    │  .subscriber │    └──────────┘
                   │  solid/   │    └──────────────┘
                   │  upload/  │
                   │  .service │
                   └───────────┘
                          │
                          ▼
                    ┌──────────┐
                    │ Servidor │
                    │  SFTP    │
                    │ :4223    │
                    └──────────┘
```

El frontend **no conoce** FastAPI. La API **no conoce** el HTML. Solo se comunican por HTTP y WebSocket.

---

## Módulos de solid que usa la API

| Módulo | Clase / Función | Uso |
|---|---|---|
| `solid/sftp/paramiko_client` | `ParamikoSFTPClient` | Conexión y transferencia de archivos al servidor SFTP |
| `solid/sftp/config` | `SFTPSettings` | Configuración SFTP desde `.env` (host, puerto, usuario, chunk_size, window_size) |
| `solid/upload/service` | `UploadService` | Validación de archivos (tipo, extensión, magic bytes, tamaño) + orquestación del upload |
| `solid/upload/config` | `UploadSettings` | Configuración de validación (tipos permitidos, extensiones, tamaño máximo) |
| `solid/upload/exceptions` | `UploadError`, `FileTypeNotAllowedError`, etc. | Excepciones de dominio (la API las traduce a HTTP 400) |
| `solid/ws/redis_publisher` | `RedisProgressPublisher` | Publicar eventos de progreso en canales Redis pub/sub |
| `solid/ws/redis_subscriber` | `RedisProgressSubscriber` | Escuchar canales Redis y reenviar mensajes al WebSocket |
| `solid/ws/config` | `WSSettings` | Configuración Redis (URL, prefijo de canales) |

**`solid/` no se modifica.** La API depende de `solid/`, no al revés.

---

## Flujo de cada operación

### Sync upload (`POST /upload`)

```
Cliente ──HTTP multipart──→ Router → Controller
                                        │
                                   Orchestrator.sync_upload()
                                        │
                              UploadService.upload_file()
                                        │
                              ├─ Valida tipo, extensión, fecha
                              ├─ Valida magic bytes (lee 16 bytes)
                              ├─ Valida tamaño máximo
                              │
                              ├─ ParamikoSFTPClient.connect()
                              ├─ ParamikoSFTPClient.ensure_directory()
                              └─ ParamikoSFTPClient.upload_file_stream()
                                   │
                                   └─ while True:
                                          f.read(chunk) → sftp.write(chunk)
                                        (BinaryIO directo desde UploadFile,
                                         sin escribir a disco)
                                        │
                              UploadResult ──→ Controller ──→ JSON response
```

**Zero temp file.** El stream del HTTP va directo al SFTP.

### Async upload (`POST /upload/async` + WebSocket)

```
Cliente ──HTTP multipart──→ Router → Controller
                                        │
                                   Orchestrator.async_upload()
                                        │
                              ├─ UploadService.validate_upload_request()
                              ├─ Guarda archivo a temp file
                              ├─ RedisStateRepository.save(estado="queued")
                              ├─ BackgroundTasks.add_task(worker)
                              └─ Responde {task_id, status:"queued"}
                                        │
    ┌───────────────────────────────────┘
    ▼
  Worker (hilo aparte)
    │
    ├─ RedisStateRepository.save(estado="running")
    ├─ UploadService.upload_file(...)
    │      └─ progress_callback ──→ RedisProgressPublisher.publish(channel)
    │                                      │
    │                                      ▼
    │                              ┌───────────────┐
    │                              │  Redis pub/sub │
    │                              │  upload:{id}:  │
    │                              │  progress      │
    │                              └───────┬───────┘
    │                                      │
    │                                      ▼
    │                              RedisProgressSubscriber.listen()
    │                                      │
    │                                      ▼
    │                              WS /upload/{id}/ws
    │                              ──────────→ Cliente (progreso en tiempo real)
    │
    ├─ RedisProgressPublisher.publish(complete/error)
    └─ RedisStateRepository.save(resultado)
              │
              ▼
       GET /upload/{id}/state ──→ Consulta estado final
```

### Health check (`GET /health`)

```
Cliente ──GET──→ /health ──→ {"status": "ok"}
```

---

## Sync vs Async

### Sync (`POST /upload`)

```
Request → valida → stream directo a SFTP → response
         └─────────── todo en secuencia ───────────┘
```

| Aspecto | Comportamiento |
|---|---|
| **Request HTTP** | Bloquea hasta que el archivo está en el SFTP |
| **Disco** | Cero — `UploadFile.file` (BinaryIO) va directo a SFTP |
| **Rendimiento** | Máximo — una sola lectura, una sola escritura |
| **Redis** | No necesita |
| **Progreso** | No hay — el cliente espera y recibe el resultado al final |
| **Cuándo usarlo** | Archivos chicos (<100MB), scripts internos, LAN, donde el cliente pueda esperar |

### Async (`POST /upload/async` + `WS /upload/{task_id}/ws`)

```
Request → valida → guarda temp → Redis → responde al toque
                                           │
         ┌──────────────────────────────────┘
         ▼  Background worker (hilo aparte)
         lee temp → stream a SFTP → publica progreso a Redis
                                      │
                                      ▼
                               WebSocket → cliente
```

| Aspecto | Comportamiento |
|---|---|
| **Request HTTP** | Vuelve al toque (milisegundos) — el upload sigue en background |
| **Disco** | 1 escritura (HTTP→temp) + 1 lectura (temp→SFTP) |
| **Rendimiento** | ~igual o ~2-5% más lento por el temp file |
| **Redis** | Necesario — pub/sub para progreso y persistencia de estado |
| **Progreso** | Tiempo real vía WebSocket (barra, %, MB/s) |
| **Cuándo usarlo** | Archivos grandes (>100MB), UI web, clients que no deben esperar, necesitan barra de progreso |

### Comparación directa

| | Sync | Async |
|---|---|---|
| **Tiempo que tarda el upload** | Igual (~3.2s para 423MB) | Igual o ~0.1s más |
| **Tiempo que espera el cliente** | 3.2s | 5ms |
| **I/O total** | 1 lectura + 1 escritura SFTP | 1 escritura disco + 1 lectura disco + 1 escritura SFTP |
| **Barra de progreso** | ❌ | ✅ |
| **Redis** | ❌ | ✅ |
| **Complejidad** | Mínima | Media (temp file, worker, Redis, WS) |
| **Mejor para** | Automatización, scripts, sync | UI web, usuarios, archivos grandes |

### En resumen

- **Sync es más rápido en tiempo total real** (sin I/O extra de disco). Usalo desde scripts, CLIs, integraciones internas.
- **Async es más rápido para el usuario** (responde al toque). Usalo desde frontend web, donde el usuario necesita feedback visual y no puede esperar.
- La diferencia de rendimiento bruto es mínima (~2-5%). La decisión no es de velocidad, es de **experiencia de usuario**.

---

## Requisitos

| Servicio | Puerto | Necesario para |
|---|---|---|
| Redis | `localhost:6379` | Async upload + WebSocket |
| SFTP | `localhost:4223` | Sync y Async (transferencia) |

Servicios Docker (si no están corriendo):

```bash
docker run -d --name redis -p 6379:6379 redis:7
docker run -d --name sftp_local -p 4223:22 atmoz/sftp \
  sftpuser:Bogota2026!:1003
```

---

## Instalar dependencias

```bash
pip install -r upload_api/requirements.txt --break-system-packages
```

> El flag `--break-system-packages` es necesario en sistemas con PEP 668.
> Si usas un virtualenv, no hace falta.

## Ejecutar API

```bash
cd /mnt/mydisc/desarrollo/python/apis/solid
python upload_api/main.py
```

Arranca en `http://localhost:8000` con hot-reload automático.

---

## Ejecutar frontend

```bash
cd /mnt/mydisc/desarrollo/python/apis/solid/upload_front
python -m http.server 3000
```

Abrir `http://localhost:3000`.

La URL de la API se configura al inicio del JavaScript (`upload_front/index.html`):

```javascript
const API = "http://localhost:8000";
```

Si la API corre en otro puerto o dominio, solo se cambia esta línea. **No tocar la API.**

---

## Endpoints

| Método | Ruta | Descripción | Cuerpo |
|---|---|---|---|
| `GET` | `/health` | Health check | — |
| `POST` | `/upload` | Sync — stream directo a SFTP | `multipart: file + tipo_archivo + fecha` |
| `POST` | `/upload/async` | Async — encola y responde al toque | `multipart: file + tipo_archivo + fecha` |
| `WS` | `/upload/{task_id}/ws` | Progreso en tiempo real vía WebSocket | — |
| `GET` | `/upload/{task_id}/state` | Estado del upload async | — |

### Tipos de archivo permitidos

| Campo | Valores |
|---|---|
| `tipo_archivo` | `REPOSITORIO` |
| Extensiones | `.xlsx`, `.xls`, `.csv`, `.pdf` |
| Tamaño máximo | 500 MB |

---

## Probar con curl

### Health check

```bash
curl http://localhost:8000/health
# {"status":"ok"}
```

### Sync upload

```bash
curl -X POST http://localhost:8000/upload \
  -F "file=@/ruta/archivo.xlsx" \
  -F "tipo_archivo=REPOSITORIO" \
  -F "fecha=2026-06-20"
```

### Async upload + estado

```bash
# Encolar
TASK=$(curl -s -X POST http://localhost:8000/upload/async \
  -F "file=@/ruta/archivo.xlsx" \
  -F "tipo_archivo=REPOSITORIO" \
  -F "fecha=2026-06-20" | python -c "import sys,json;print(json.load(sys.stdin)['task_id'])")

# Consultar estado
curl -s "http://localhost:8000/upload/$TASK/state"
```

### WebSocket progreso

```bash
# Con websocat
websocat ws://localhost:8000/upload/$TASK/ws

# O desde Python
python -c "
import asyncio, websockets
async def listen():
    async with websockets.connect('ws://localhost:8000/upload/$TASK/ws') as ws:
        async for msg in ws:
            print(msg)
asyncio.run(listen())
"
```

### Login
```bash
# 1. Obtener token (ROPC flow)
TOKEN=$(curl -s -X POST http://localhost:8080/realms/myrealm/protocol/openid-connect/token \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "client_id=api-load-files" \
  -d "username=nelson" \
  -d "password=8203" \
  -d "grant_type=password" | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])")

# 2. Subir archivo con ese token
curl -s -X POST http://localhost:8000/upload \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@/home/nian/Downloads/cm-rec/SR2104000_RPT_REPOSITORIOADMIN_SIGLA_20260515124939.csv" \
  -F "tipo_archivo=REPOSITORIO" \
  -F "fecha=2026-06-21"
```

### Swagger UI

```
http://localhost:8000/docs
```

---

## Probar con el frontend

| Paso | Acción |
|---|---|
| 1 | Abrir `http://localhost:3000` |
| 2 | Seleccionar archivo (`.xlsx`, `.csv`, `.pdf`) |
| 3 | Elegir `REPOSITORIO` y fecha |
| 4 | Click **Subir** |
| 5 | Ver barra de progreso actualizarse en tiempo real |
| 6 | Al completar, muestra "Archivo subido correctamente" |

---

## Estructura del proyecto

```
upload_api/
  main.py                          FastAPI app + /health
  dependencies.py                  DI wiring
  settings.py                      APISettings (host, port, temp_dir, redis_url)
  repositories/
    protocol.py                    IStateRepository (Protocol)
    redis_repo.py                  RedisStateRepository
  controllers/
    upload.py                      UploadController (HTTP layer)
  services/
    orchestrator.py                UploadOrchestrator (business logic)
  schemas/
    upload.py                      Pydantic models
  routers/
    upload.py                      Endpoints REST
    ws.py                          WebSocket progreso
  .env                             Variables de entorno
  requirements.txt                 Dependencias

upload_front/
  index.html                       Frontend estático (HTML + JS vanilla)

solid/                              ← Módulos reutilizables (no se modifican)
  sftp/paramiko_client.py           Cliente SFTP
  sftp/config.py                   Configuración SFTP
  upload/service.py                Servicio de upload + validación
  upload/config.py                 Configuración de validación
  upload/exceptions.py             Excepciones de dominio
  ws/redis_publisher.py            Publicador Redis pub/sub
  ws/redis_subscriber.py           Suscriptor Redis pub/sub
  ws/config.py                     Configuración WebSocket/Redis
```

---

## Variables de entorno (`.env`)

```ini
API_HOST=0.0.0.0
API_PORT=8000
TEMP_DIR=/tmp/upload_api
REDIS_URL=redis://localhost:6379/0

SFTP_HOST=localhost
SFTP_PORT=4223
SFTP_USER=sftpuser
SFTP_PASS=Bogota2026!
SFTP_UPLOAD_DIR=/upload
SFTP_CHUNK_SIZE=16777216
SFTP_WINDOW_SIZE=67108864
SFTP_TIMEOUT_SECONDS=30
```

---

## Dependencias

```
# upload_api/requirements.txt
fastapi
uvicorn[standard]
redis
python-dotenv
pydantic-settings
python-jose[cryptography]
requests
httpx
slowapi
```

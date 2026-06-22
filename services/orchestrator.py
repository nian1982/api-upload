import os
import shutil
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from fastapi import BackgroundTasks
from solid.sftp.paramiko_client import ParamikoSFTPClient
from solid.upload.exceptions import UploadError
from solid.upload.service import UploadService
from solid.ws.redis_publisher import RedisProgressPublisher

from upload_api.repositories.protocol import IStateRepository
from upload_api.schemas.upload import AsyncUploadResponse, TaskStatusResponse, UploadResponse
from upload_api.settings import APISettings


STORE_PREFIX = "upload"
STATE_TTL = 3600


def _result_to_dict(r) -> dict:
    return {
        "success": r.success,
        "id": str(r.id),
        "file_name": r.file_name,
        "extension": r.extension,
        "size_bytes": r.size_bytes,
        "size_display": r.size_display,
        "upload_path": r.upload_path,
        "upload_time_seconds": r.upload_time_seconds,
        "tipo_archivo": r.tipo_archivo,
        "fecha": r.fecha,
        "uploaded_at": r.uploaded_at.isoformat() if r.uploaded_at else None,
        "error": r.error,
        "error_code": r.error_code,
    }


def _format_size(bytes_: int) -> str:
    size = float(bytes_)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.2f} {unit}"
        size /= 1024
    return f"{size:.2f} TB"


def _get_extension(file_name: str) -> str:
    idx = file_name.rfind(".")
    return file_name[idx:].lower() if idx != -1 else ""


def _cleanup_temp(file_path: str) -> None:
    try:
        if os.path.exists(file_path):
            os.remove(file_path)
        parent = os.path.dirname(file_path)
        if os.path.isdir(parent) and not os.listdir(parent):
            os.rmdir(parent)
    except OSError:
        pass


class UploadOrchestrator:
    def __init__(
        self,
        upload_service: UploadService,
        sftp_client: ParamikoSFTPClient,
        publisher: RedisProgressPublisher,
        state_repo: IStateRepository,
        settings: APISettings,
    ):
        self._service = upload_service
        self._sftp = sftp_client
        self._publisher = publisher
        self._state_repo = state_repo
        self._settings = settings

    def sync_upload(self, file, tipo_archivo: str, fecha: str) -> UploadResponse:
        result = self._service.upload_file(file.filename, file.file, tipo_archivo, fecha)
        return UploadResponse(**_result_to_dict(result))

    def async_upload(
        self,
        file,
        tipo_archivo: str,
        fecha: str,
        background_tasks: BackgroundTasks,
    ) -> AsyncUploadResponse:
        self._service.validate_upload_request(file.filename, tipo_archivo, fecha, file_obj=file.file)
        file.file.seek(0)

        task_id = str(uuid4())
        temp_path = self._save_temp_file(file, task_id)

        channel = f"{STORE_PREFIX}:{task_id}:progress"
        state_key = f"{STORE_PREFIX}:{task_id}:state"

        self._state_repo.save(state_key, {
            "status": "queued",
            "task_id": task_id,
            "file_name": file.filename,
            "tipo_archivo": tipo_archivo,
            "fecha": fecha,
        }, ttl=STATE_TTL)

        background_tasks.add_task(
            self._run_async_worker,
            task_id=task_id,
            file_path=str(temp_path),
            file_name=file.filename,
            tipo_archivo=tipo_archivo,
            fecha=fecha,
            channel=channel,
            state_key=state_key,
        )

        return self._build_async_response(task_id, file, temp_path, tipo_archivo, fecha)

    def get_task_state(self, task_id: str) -> TaskStatusResponse | None:
        state_key = f"{STORE_PREFIX}:{task_id}:state"
        state = self._state_repo.get(state_key)
        if not state:
            return None
        result_data = state.get("result")
        return TaskStatusResponse(
            task_id=task_id,
            status=state.get("status", "unknown"),
            result=UploadResponse(**result_data) if result_data else None,
            error=state.get("error"),
        )

    def _save_temp_file(self, file, task_id: str) -> Path:
        temp_dir = Path(self._settings.temp_dir) / task_id
        temp_dir.mkdir(parents=True, exist_ok=True)
        temp_path = temp_dir / file.filename
        try:
            with open(temp_path, "wb") as dest:
                shutil.copyfileobj(file.file, dest)
            return temp_path
        except OSError:
            raise IOError("Failed to save uploaded file to temporary storage")

    def _build_async_response(
        self, task_id: str, file, temp_path: Path, tipo_archivo: str, fecha: str,
    ) -> AsyncUploadResponse:
        extension = _get_extension(file.filename or "")
        date_compressed = fecha.replace("-", "")
        hour = datetime.now().strftime("%H")
        upload_path = f"{self._service._upload_dir.rstrip('/')}/{tipo_archivo}/{date_compressed}/{hour}/{file.filename}"
        return AsyncUploadResponse(
            task_id=task_id,
            status="queued",
            message="File received and queued for upload",
            file_name=file.filename or "",
            extension=extension,
            size_bytes=os.path.getsize(temp_path),
            size_display=_format_size(os.path.getsize(temp_path)),
            upload_path=upload_path,
            tipo_archivo=tipo_archivo,
            fecha=fecha,
            enqueued_at=datetime.now().isoformat(),
        )

    def _run_async_worker(
        self,
        task_id: str,
        file_path: str,
        file_name: str,
        tipo_archivo: str,
        fecha: str,
        channel: str,
        state_key: str,
    ) -> None:
        service = UploadService(self._sftp, settings=self._service._settings)

        def progress(sent: int, total: int) -> None:
            pct = (sent / total * 100) if total else 0
            self._publisher.publish(channel, {
                "type": "progress", "sent": sent, "total": total, "percent": round(pct, 1),
            })

        self._update_state(state_key, status="running")

        try:
            with open(file_path, "rb") as f:
                result = service.upload_file(
                    file_name, f, tipo_archivo, fecha,
                    progress_callback=progress,
                    total_bytes=os.path.getsize(file_path),
                )

            self._publisher.publish(channel, {
                "type": "complete",
                "upload_path": result.upload_path,
                "file_name": result.file_name,
                "success": result.success,
            })
            self._state_repo.save(state_key, {
                "status": "complete" if result.success else "error",
                "result": _result_to_dict(result),
            }, ttl=STATE_TTL)

        except UploadError as e:
            self._publisher.publish(channel, {"type": "error", "error": e.message, "error_code": e.code})
            self._state_repo.save(state_key, {"status": "error", "error": e.message, "error_code": e.code}, ttl=STATE_TTL)
        except Exception as e:
            self._publisher.publish(channel, {"type": "error", "error": str(e), "error_code": "UPLOAD_ERROR"})
            self._state_repo.save(state_key, {"status": "error", "error": str(e), "error_code": "UPLOAD_ERROR"}, ttl=STATE_TTL)
        finally:
            _cleanup_temp(file_path)

    def _update_state(self, state_key: str, status: str, **extra) -> None:
        current = self._state_repo.get(state_key) or {}
        self._state_repo.save(state_key, {**current, "status": status, **extra}, ttl=STATE_TTL)

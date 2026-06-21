from fastapi import BackgroundTasks, HTTPException, UploadFile, status
from solid.upload.exceptions import UploadError

from upload_api.schemas.upload import AsyncUploadResponse, TaskStatusResponse, UploadResponse
from upload_api.services.orchestrator import UploadOrchestrator


class UploadController:
    def __init__(self, orchestrator: UploadOrchestrator):
        self._orchestrator = orchestrator

    def sync(self, tipo_archivo: str, fecha: str, file: UploadFile) -> UploadResponse:
        if not file.filename:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="No file provided")
        try:
            return self._orchestrator.sync_upload(file, tipo_archivo, fecha)
        except UploadError as e:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=e.message)

    def async_upload(
        self, tipo_archivo: str, fecha: str, file: UploadFile, background_tasks: BackgroundTasks,
    ) -> AsyncUploadResponse:
        if not file.filename:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="No file provided")
        try:
            return self._orchestrator.async_upload(file, tipo_archivo, fecha, background_tasks)
        except UploadError as e:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=e.message)

    def get_task_state(self, task_id: str) -> TaskStatusResponse:
        result = self._orchestrator.get_task_state(task_id)
        if result is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Task not found or expired")
        return result

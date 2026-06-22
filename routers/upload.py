from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, UploadFile

from upload_api.controllers.upload import UploadController
from upload_api.dependencies import get_upload_controller, get_upload_settings, require_role
from upload_api.schemas.upload import AsyncUploadResponse, TaskStatusResponse, UploadResponse

router = APIRouter(prefix="/upload", tags=["upload"])


@router.get("/types")
def upload_types(settings=Depends(get_upload_settings)):
    return {"types": settings.allowed_file_types_list}


@router.post("", response_model=UploadResponse)
def upload_sync(
    tipo_archivo: str = Form(...),
    fecha: str = Form(...),
    file: UploadFile = File(...),
    ctrl: UploadController = Depends(get_upload_controller),
    _user: dict = Depends(require_role("api-load-files", "load_files.upload")),
):
    return ctrl.sync(tipo_archivo, fecha, file)


@router.post("/async", response_model=AsyncUploadResponse)
def upload_async(
    tipo_archivo: str = Form(...),
    fecha: str = Form(...),
    file: UploadFile = File(...),
    background_tasks: BackgroundTasks = BackgroundTasks(),
    ctrl: UploadController = Depends(get_upload_controller),
    _user: dict = Depends(require_role("api-load-files", "load_files.upload")),
):
    return ctrl.async_upload(tipo_archivo, fecha, file, background_tasks)


@router.get("/{task_id}/state", response_model=TaskStatusResponse)
def get_task_state(
    task_id: str,
    ctrl: UploadController = Depends(get_upload_controller),
    _user: dict = Depends(require_role("api-load-files", "load_files.upload")),
):
    return ctrl.get_task_state(task_id)

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class UploadResponse(BaseModel):
    success: bool
    id: str
    file_name: str
    extension: str
    size_bytes: int
    size_display: str
    upload_path: str
    upload_time_seconds: float
    tipo_archivo: str
    fecha: str
    uploaded_at: Optional[str] = None
    error: Optional[str] = None
    error_code: Optional[str] = None


class AsyncUploadResponse(BaseModel):
    task_id: str
    status: str
    message: str
    file_name: str
    extension: str
    size_bytes: int
    size_display: str
    upload_path: str
    tipo_archivo: str
    fecha: str
    enqueued_at: str


class TaskStatusResponse(BaseModel):
    task_id: str
    status: str
    result: Optional[UploadResponse] = None
    error: Optional[str] = None


class WsMessage(BaseModel):
    type: str = Field(description="starting | progress | complete | error")
    sent: int = 0
    total: int = 0
    percent: float = 0.0
    upload_path: str = ""
    file_name: str = ""
    error: str = ""
    error_code: str = ""

from functools import lru_cache

from solid.sftp.config import SFTPSettings
from solid.sftp.paramiko_client import ParamikoSFTPClient
from solid.upload.config import UploadSettings
from solid.upload.service import UploadService
from solid.ws.redis_publisher import RedisProgressPublisher

from upload_api.controllers.upload import UploadController
from upload_api.repositories.redis_repo import RedisStateRepository
from upload_api.services.orchestrator import UploadOrchestrator
from upload_api.settings import APISettings


@lru_cache
def get_api_settings() -> APISettings:
    return APISettings()


@lru_cache
def get_sftp_settings() -> SFTPSettings:
    return SFTPSettings()


@lru_cache
def get_upload_settings() -> UploadSettings:
    return UploadSettings()


def get_sftp_client() -> ParamikoSFTPClient:
    return ParamikoSFTPClient(get_sftp_settings())


def get_upload_service() -> UploadService:
    return UploadService(get_sftp_client(), get_upload_settings())


def get_redis_publisher() -> RedisProgressPublisher:
    return RedisProgressPublisher()


def get_state_repository() -> RedisStateRepository:
    return RedisStateRepository(get_api_settings().redis_url)


def get_orchestrator() -> UploadOrchestrator:
    return UploadOrchestrator(
        upload_service=get_upload_service(),
        sftp_client=get_sftp_client(),
        publisher=get_redis_publisher(),
        state_repo=get_state_repository(),
        settings=get_api_settings(),
    )


def get_upload_controller() -> UploadController:
    return UploadController(get_orchestrator())

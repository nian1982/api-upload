from functools import lru_cache

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer
from solid.sftp.config import SFTPSettings
from solid.sftp.paramiko_client import ParamikoSFTPClient
from solid.upload.config import UploadSettings
from solid.upload.service import UploadService
from solid.ws.redis_publisher import RedisProgressPublisher

from upload_security.config import KeycloakSettings
from upload_security.exceptions import InvalidTokenError
from upload_security.token import has_role, verify_token

from upload_api.controllers.upload import UploadController
from upload_api.repositories.redis_repo import RedisStateRepository
from upload_api.services.orchestrator import UploadOrchestrator
from upload_api.settings import APISettings

_security = HTTPBearer()


@lru_cache
def get_api_settings() -> APISettings:
    return APISettings()


@lru_cache
def get_keycloak_settings() -> KeycloakSettings:
    return KeycloakSettings()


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


def get_current_user(
    credentials=Depends(_security),
    settings: KeycloakSettings = Depends(get_keycloak_settings),
) -> dict:
    try:
        payload = verify_token(credentials.credentials, settings)
    except InvalidTokenError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Sesión expirada")
    if not payload:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Token invalido o expirado")
    return payload


def require_role(client_id: str, role: str):
    def checker(
        payload: dict = Depends(get_current_user),
    ) -> dict:
        if not has_role(payload, client_id, role):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                detail=f"Se requiere el rol '{role}' para el cliente '{client_id}'",
            )
        return payload
    return checker

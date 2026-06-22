from fastapi import APIRouter, Depends, HTTPException, Request
from httpx import AsyncClient
from pydantic import BaseModel

from upload_security.config import KeycloakSettings

from upload_api.dependencies import get_keycloak_settings
from upload_api.limiter import limiter

router = APIRouter(tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


async def _call_keycloak(
    kc: KeycloakSettings, data: dict
) -> dict:
    token_url = f"{kc.url}/realms/{kc.realm}/protocol/openid-connect/token"
    async with AsyncClient() as client:
        resp = await client.post(token_url, data=data)
    if resp.status_code != 200:
        detail = (
            resp.json().get("error_description")
            or resp.json().get("error", "Error de autenticación")
        )
        raise HTTPException(resp.status_code, detail)
    return resp.json()


@router.post("/auth/token")
@limiter.limit("5/minute")
async def auth_token(
    request: Request,
    body: LoginRequest,
    kc: KeycloakSettings = Depends(get_keycloak_settings),
):
    data = await _call_keycloak(kc, {
        "client_id": kc.client_id,
        "username": body.username,
        "password": body.password,
        "grant_type": "password",
    })
    return {
        "access_token": data["access_token"],
        "expires_in": data["expires_in"],
        "refresh_token": data.get("refresh_token"),
    }


@router.post("/auth/refresh")
@limiter.limit("10/minute")
async def auth_refresh(
    request: Request,
    body: RefreshRequest,
    kc: KeycloakSettings = Depends(get_keycloak_settings),
):
    data = await _call_keycloak(kc, {
        "client_id": kc.client_id,
        "refresh_token": body.refresh_token,
        "grant_type": "refresh_token",
    })
    return {
        "access_token": data["access_token"],
        "expires_in": data["expires_in"],
        "refresh_token": data.get("refresh_token"),
    }

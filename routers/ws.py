from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from solid.ws.config import WSSettings
from solid.ws.redis_subscriber import RedisProgressSubscriber

from upload_security.config import KeycloakSettings
from upload_security.exceptions import InvalidTokenError, RoleRequiredError
from upload_security.ws import validate_ws_token

from upload_api.dependencies import get_keycloak_settings, get_orchestrator
from upload_api.services.orchestrator import UploadOrchestrator

router = APIRouter()


@router.websocket("/upload/{task_id}/ws")
async def upload_progress_ws(
    websocket: WebSocket,
    task_id: str,
    token: str = Query(...),
    orch: UploadOrchestrator = Depends(get_orchestrator),
    kc_settings: KeycloakSettings = Depends(get_keycloak_settings),
):
    try:
        validate_ws_token(token, kc_settings, "api-load-files", "load_files.upload")
    except InvalidTokenError:
        await websocket.close(code=4001, reason="Token invalido o expirado")
        return
    except RoleRequiredError as e:
        await websocket.close(code=4002, reason=e.message)
        return

    await websocket.accept()
    subscriber = RedisProgressSubscriber(WSSettings())
    channel = f"upload:{task_id}:progress"

    try:
        state = orch.get_task_state(task_id)
        if state:
            if state.status == "complete":
                await websocket.send_json({"type": "complete", "result": state.result.model_dump() if state.result else {}})
                return
            if state.status == "error":
                await websocket.send_json({"type": "error", "error": state.error or ""})
                return

        await subscriber.subscribe(channel)
        async for message in subscriber.listen():
            await websocket.send_json(message)
            if message.get("type") in ("complete", "error"):
                break

    except WebSocketDisconnect:
        pass
    finally:
        try:
            await subscriber.unsubscribe(channel)
            await subscriber.close()
        except Exception:
            pass

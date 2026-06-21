from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from solid.ws.config import WSSettings
from solid.ws.redis_subscriber import RedisProgressSubscriber

from upload_api.dependencies import get_orchestrator
from upload_api.services.orchestrator import UploadOrchestrator

router = APIRouter()


@router.websocket("/upload/{task_id}/ws")
async def upload_progress_ws(
    websocket: WebSocket,
    task_id: str,
    orch: UploadOrchestrator = Depends(get_orchestrator),
):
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
        await subscriber.unsubscribe(channel)
        await subscriber.close()

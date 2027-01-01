from app.access import customer_owner, same_origin, limit

"""
WebSocket endpoint for the AI Pharmacy Assistant.
"""

import time
import asyncio
from schemas.chat import ChatRequest

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from services.conversation import conversation_service
from services.logger import logger

router = APIRouter()


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """
    WebSocket endpoint.

    Expected JSON message:

    {
        "session_id": "mihir",
        "message": "Hello"
    }
    """

    try:
        if not same_origin(websocket):
            raise ValueError()
        owner = await asyncio.to_thread(customer_owner, websocket)
        limit(("socket", owner), 20)
    except Exception:
        await websocket.close(code=1008)
        return
    await websocket.accept()

    logger.info("WebSocket client connected.")

    try:
        while True:

            data = await websocket.receive_json()

            validated = ChatRequest.model_validate({"session_id": "default", **data})
            session_id = await asyncio.to_thread(customer_owner, websocket)
            limit(("turn", session_id), 30)
            message = data.get("message", "")

            ws_start = time.perf_counter()
            response = await asyncio.to_thread(
                conversation_service.chat,
                language=validated.language,
                session_id=session_id,
                message=message,
            )

            await websocket.send_json({"response": response})
            ws_ms = (time.perf_counter() - ws_start) * 1000
            logger.info(
                f"[{session_id}] [Latency] WebSocket /ws E2E took: {ws_ms:.2f} ms"
            )

    except WebSocketDisconnect:

        logger.info("Client disconnected.")

    except Exception as e:

        logger.warning("Socket closed (%s)", type(e).__name__)

        await websocket.send_json({"error": "Unable to complete request."})

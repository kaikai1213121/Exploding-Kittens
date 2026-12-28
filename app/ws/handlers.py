"""WebSocket 消息路由（接入层的收发循环与 JSON 解析）。"""
import json
import uuid

from fastapi import WebSocket, WebSocketDisconnect

from app.services.room_manager import RoomManager


class WSHandler:
    def __init__(self, rm: RoomManager) -> None:
        self.rm = rm

    async def handle(self, websocket: WebSocket) -> None:
        await websocket.accept()
        session_id = uuid.uuid4().hex
        await self.rm.register_session(session_id, websocket)
        try:
            while True:
                text = await websocket.receive_text()
                try:
                    msg = json.loads(text)
                except json.JSONDecodeError:
                    await self.rm.send_session_error(session_id, "消息必须是合法 JSON")
                    continue
                await self.rm.dispatch(session_id, msg)
        except WebSocketDisconnect:
            pass
        finally:
            await self.rm.unregister(session_id)
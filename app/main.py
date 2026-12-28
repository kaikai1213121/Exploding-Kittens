"""FastAPI 入口：静态资源托管 + WebSocket 路由。"""
from pathlib import Path

from fastapi import FastAPI, WebSocket
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from app.services.room_manager import RoomManager
from app.ws.handlers import WSHandler

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
MUSIC_DIR = BASE_DIR.parent / "music"

app = FastAPI(title="炸弹猫（Exploding Kittens 魔改版）")

room_manager = RoomManager()
ws_handler = WSHandler(room_manager)


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    await ws_handler.handle(websocket)


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.mount("/music", StaticFiles(directory=MUSIC_DIR), name="music")
"""
FastAPI 進入點
==============
    GET  /api/health      健康檢查
    WS   /ws              即時雙向通道（每條連線 = 一台獨立的模擬設備）
    GET  /                前端 (frontend/dist) 靜態檔案

WebSocket 協定 (JSON)
    Client → Server : {"id": 1, "type": "host.send", "name": "S1F13", "params": {...}}
                      {"id": 2, "type": "host.sml", "text": "S1F1 W ."}
                      {"id": 3, "type": "operator", "action": "online"}
                      {"id": 4, "type": "fault", "name": "over_temp", "active": true}
                      {"id": 5, "type": "scenario.start", "name": "standard_production"}
    Server → Client : hello / state (4 Hz) / packet / log / transition / result
"""
from __future__ import annotations

import asyncio
import contextlib
import os
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .sim.session import SimulationSession

MAX_SESSIONS = int(os.getenv("SEMIGEM_MAX_SESSIONS", "50"))
STATE_INTERVAL = 0.25
DIST = Path(os.getenv("SEMIGEM_DIST", Path(__file__).resolve().parents[2] / "frontend" / "dist"))

app = FastAPI(title="SemiGem-Sim", version=__version__)
_sessions: set[SimulationSession] = set()


@app.get("/api/health")
async def health() -> dict:
    return {"status": "ok", "version": __version__, "sessions": len(_sessions)}


@app.websocket("/ws")
async def ws_endpoint(websocket: WebSocket) -> None:
    await websocket.accept()
    if len(_sessions) >= MAX_SESSIONS:
        await websocket.send_json({"type": "error", "data": {"message": "伺服器連線數已滿，請稍後再試"}})
        await websocket.close()
        return

    session = SimulationSession()
    _sessions.add(session)
    await session.start()
    # hello 已包含啟動期間的封包/日誌歷史 → 先清空佇列再取快照，避免重複推送
    while not session.queue.empty():
        session.queue.get_nowait()
    await websocket.send_json({"type": "hello", "data": session.hello()})

    async def writer() -> None:
        """單一 writer：事件即時轉發 + 每 250ms 推一次完整狀態快照"""
        loop = asyncio.get_running_loop()
        next_state = loop.time()
        while True:
            timeout = max(0.0, next_state - loop.time())
            try:
                item = await asyncio.wait_for(session.queue.get(), timeout)
                batch = [item]
                while not session.queue.empty() and len(batch) < 200:
                    batch.append(session.queue.get_nowait())
                await websocket.send_json({"type": "batch", "data": batch})
            except asyncio.TimeoutError:
                pass
            if loop.time() >= next_state:
                await websocket.send_json({"type": "state", "data": session.snapshot()})
                next_state = loop.time() + STATE_INTERVAL

    async def run_command(cmd: dict) -> None:
        result = await session.handle(cmd)
        session.emit("result", {"id": cmd.get("id"), **result})

    writer_task = asyncio.create_task(writer())
    pending: set[asyncio.Task] = set()
    try:
        while True:
            cmd = await websocket.receive_json()
            task = asyncio.create_task(run_command(cmd))
            pending.add(task)
            task.add_done_callback(pending.discard)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        writer_task.cancel()
        for t in pending:
            t.cancel()
        with contextlib.suppress(Exception):
            await session.stop()
        _sessions.discard(session)


if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    async def spa(path: str) -> FileResponse:
        target = DIST / path
        if path and target.is_file():
            return FileResponse(target)
        return FileResponse(DIST / "index.html")

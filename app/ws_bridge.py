"""WebSocket bridge for legacy threaded games (Blob Royale & TD) and live Wallboard push."""
import asyncio
import json
import threading
from typing import Any

from fastapi import WebSocket


class AsyncWsConn:
    """Thread-safe adapter presenting the .push(bytes) / .close() interface used by blob_arena & tower_defense."""

    def __init__(self, websocket: WebSocket, loop: asyncio.AbstractEventLoop):
        self.ws = websocket
        self.loop = loop
        self.queue: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=12)
        self.closed = False
        self._lock = threading.Lock()
        self._sender_task = asyncio.ensure_future(self._sender())

    def push(self, data: bytes, op: int = 1) -> None:
        if self.closed or op != 1:
            return
        try:
            self.loop.call_soon_threadsafe(self._enqueue, data)
        except RuntimeError:
            self.closed = True

    def _enqueue(self, data: bytes) -> None:
        if self.closed:
            return
        if self.queue.full():
            try:
                self.queue.get_nowait()  # drop oldest frame so slow phones never lag behind
            except asyncio.QueueEmpty:
                pass
        try:
            self.queue.put_nowait(data)
        except asyncio.QueueFull:
            pass

    async def _sender(self) -> None:
        try:
            while True:
                item = await self.queue.get()
                if item is None:
                    break
                await self.ws.send_text(item.decode("utf-8", errors="replace"))
        except Exception:
            pass
        finally:
            self.closed = True

    def close(self) -> None:
        with self._lock:
            if self.closed:
                return
            self.closed = True
        try:
            self.loop.call_soon_threadsafe(self._enqueue_close)
        except RuntimeError:
            pass

    def _enqueue_close(self) -> None:
        while not self.queue.empty():
            try:
                self.queue.get_nowait()
            except asyncio.QueueEmpty:
                break
        try:
            self.queue.put_nowait(None)
        except asyncio.QueueFull:
            pass


def send(conn: AsyncWsConn, obj: dict[str, Any]) -> None:
    conn.push(json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


class BoardHub:
    """Live push hub for TV kiosks and connected browser clients (/ws/board)."""

    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    def notify_sync(self, event_type: str = "state", payload: dict[str, Any] | None = None) -> None:
        """Safe to call from background simulation threads or sync routes."""
        if not self._loop or not self._clients:
            return
        msg = json.dumps({"t": event_type, **(payload or {})}, separators=(",", ":"), ensure_ascii=False)
        try:
            self._loop.call_soon_threadsafe(asyncio.create_task, self._broadcast(msg))
        except RuntimeError:
            pass

    async def broadcast_async(self, event_type: str = "state", payload: dict[str, Any] | None = None) -> None:
        if not self._clients:
            return
        msg = json.dumps({"t": event_type, **(payload or {})}, separators=(",", ":"), ensure_ascii=False)
        await self._broadcast(msg)

    async def _broadcast(self, msg: str) -> None:
        dead: list[WebSocket] = []
        for ws in list(self._clients):
            try:
                await ws.send_text(msg)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)


board_hub = BoardHub()

"""What is happening right now: call rooms and the phones connected for incoming calls.

Lives in this one process's memory (the server runs as one process). Shared by the call code in
main.py and the admin panel (admin.py), which shows live calls and can end them.
"""
import asyncio
import json
import logging
from typing import Dict, List, Optional

from fastapi import WebSocket

logger = logging.getLogger("langcall")

# room_id → {slot: ws, lang_slot: language, uid_slot: user id, created: unix time,
#            connected_at: unix time both were first connected, limit_task: …, meter: …}
rooms: Dict[str, dict] = {}
# user_id → notification WebSocket
notify_sockets: Dict[int, WebSocket] = {}

SLOTS = ("user_a", "user_b")


async def send(ws: Optional[WebSocket], payload: dict):
    if ws is None:
        return
    try:
        await ws.send_text(json.dumps(payload))
    except Exception:
        pass   # that person just left; nothing to do


async def push_notification(user_id: int, payload: dict):
    ws = notify_sockets.get(user_id)
    if ws:
        try:
            await ws.send_text(json.dumps(payload))
        except Exception:
            if notify_sockets.get(user_id) is ws:
                notify_sockets.pop(user_id, None)


_background: set = set()


def in_background(coro) -> asyncio.Task:
    """Runs a coroutine without waiting for it (and keeps it referenced until it finishes)."""
    task = asyncio.create_task(coro)
    _background.add(task)
    task.add_done_callback(_background.discard)
    return task


async def _close(ws: WebSocket, code: int) -> None:
    try:
        # Waits for the phone to answer the close (up to 10 s on a bad network): run these together
        await ws.close(code=code)
    except Exception:
        pass


async def end_call(room_id: str, reason: str, messages: dict):
    """The server ends the call: each person is told why (messages: user id → text, "*" for
    anyone else), then disconnected."""
    room = rooms.get(room_id)
    if not room:
        return
    sockets = [(slot, room.get(slot)) for slot in SLOTS if room.get(slot) is not None]
    for slot, ws in sockets:
        await send(ws, {"type": "call_ended", "reason": reason,
                        "msg": messages.get(room.get(f"uid_{slot}"), messages["*"])})
    await asyncio.gather(*(_close(ws, 1000) for _, ws in sockets))


def rooms_of(user_id: int) -> List[str]:
    return [rid for rid, room in list(rooms.items())
            if any(room.get(f"uid_{s}") == user_id for s in SLOTS)]


def both_connected(room: dict) -> bool:
    return room.get("user_a") is not None and room.get("user_b") is not None


async def disconnect_user(user_id: int, own_message: str):
    """Ends this account's calls and drops its incoming-call connection: used when an admin
    suspends or deletes it. Its next reconnect is refused, and the app signs out."""
    jobs = [end_call(room_id, "account_closed", {user_id: own_message, "*": "The call has ended."})
            for room_id in rooms_of(user_id)]
    ws = notify_sockets.pop(user_id, None)
    if ws is not None:
        jobs.append(_close(ws, 4001))
    await asyncio.gather(*jobs)

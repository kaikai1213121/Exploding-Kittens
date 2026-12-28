"""房间管理：建房 / 加入 / 开局 / 消息分发 / 私有·全局广播 / 超时布防。"""
import asyncio
import json
import random
import time
from typing import Optional

from fastapi import WebSocket

from app import config
from app.models.game import Game, GameStatus, PendingType
from app.models.player import Player
from app.services.timer import TimeoutScheduler
from app.ws import protocol as P


def _room_code() -> str:
    return str(random.randint(100000, 999999))


class RoomManager:
    def __init__(self) -> None:
        self.rooms: dict[str, Game] = {}
        # session_id 仅用于「尚未绑定玩家」的临时连接
        self.sessions: dict[str, WebSocket] = {}
        self.player_by_session: dict[str, str] = {}
        self.ws_by_player: dict[str, WebSocket] = {}
        self.room_by_player: dict[str, str] = {}
        self.offline_timers: dict[str, asyncio.Task] = {}
        self.timers = TimeoutScheduler()

    # ------------------------------------------------------------------ #
    # 连接生命周期
    # ------------------------------------------------------------------ #
    async def register_session(self, session_id: str, ws: WebSocket) -> None:
        self.sessions[session_id] = ws

    async def unregister(self, session_id: str) -> None:
        ws = self.sessions.pop(session_id, None)
        pid = self.player_by_session.pop(session_id, None)
        if not pid or ws is None:
            return
        if self.ws_by_player.get(pid) is not ws:
            return  # 该会话已被重连替换，忽略旧连接断开

        self.ws_by_player.pop(pid, None)
        room = self._room(pid)
        if room is None:
            return
        player = room.get_player(pid)
        if player is None:
            return
        player.is_connected = False

        if room.status == GameStatus.PLAYING:
            await self._broadcast_room_state(room)      # 对局中：永久保留，交给超时兜底
            return
        if room.status == GameStatus.FINISHED:
            if not self._remove_player(room, pid):       # 结算阶段：立即清理
                self.rooms.pop(room.id, None)
                return
            await self._broadcast_room_state(room)
            return
        # 大厅：先标记离线，25 秒内未重连再清理
        self.offline_timers[pid] = asyncio.create_task(self._schedule_lobby_cleanup(room, pid))
        await self._broadcast_room_state(room)

    def _remove_player(self, room: Game, pid: str) -> bool:
        room.remove_player(pid)
        self.room_by_player.pop(pid, None)
        task = self.offline_timers.pop(pid, None)
        if task:
            task.cancel()
        return bool(room.players)

    async def _schedule_lobby_cleanup(self, room: Game, pid: str) -> None:
        await asyncio.sleep(config.LOBBY_OFFLINE_GRACE)
        self.offline_timers.pop(pid, None)
        if room.id not in self.rooms or room.status != GameStatus.WAITING:
            return
        player = room.get_player(pid)
        if player is None or player.is_connected:
            return
        if not self._remove_player(room, pid):
            self.rooms.pop(room.id, None)
            return
        await self._broadcast_room_state(room)

    async def reconnect(self, session_id: str, player_id: str, room_id: str) -> None:
        room = self.rooms.get(room_id)
        player = room.get_player(player_id) if room else None
        if player is None:
            await self.send_session_error(session_id, "重连失败，请重新加入房间")
            return

        task = self.offline_timers.pop(player_id, None)
        if task:
            task.cancel()

        self.player_by_session[session_id] = player_id
        self.ws_by_player[player_id] = self.sessions[session_id]
        self.room_by_player[player_id] = room_id
        player.is_connected = True

        await self._send(player_id, {
            "type": P.S_JOINED,
            "data": {"player_id": player_id, "room_id": room_id},
        })
        await self._broadcast_room_state(room)

        if room.status == GameStatus.PLAYING and not player.is_out:
            await self._send_player_state(room, player)

    async def _send_player_state(self, room: Game, player: Player) -> None:
        await self._send(player.id, {
            "type": P.S_YOUR_HAND,
            "data": {"hand": [c.to_front() for c in player.hand]},
        })

        pending = room.pending
        if pending is not None:
            if pending.kind == PendingType.DEFUSE and pending.actor_id == player.id:
                await self._send(player.id, {"type": P.S_DEFUSE_REQUIRED,
                                             "data": {"has_defuse": player.has_defuse,
                                                      "deadline": room.deadline}})
            elif pending.kind == PendingType.GIVE_CARD and pending.target_id == player.id:
                await self._send(player.id, {"type": P.S_GIFT_PROMPT,
                                             "data": {"from_id": pending.actor_id,
                                                      "deadline": room.deadline}})
            elif pending.kind == PendingType.CHOOSE_TARGET and pending.actor_id == player.id:
                await self._send(player.id, {"type": P.S_TARGET_REQUIRED,
                                             "data": {"card_type": pending.card_type.value,
                                                      "deadline": room.deadline}})
        elif room.current_player_id == player.id:
            await self._send(player.id, {"type": P.S_TURN_START,
                                         "data": {"player_id": player.id,
                                                  "rounds": room.remaining_rounds,
                                                  "deadline": room.deadline}})

    # ------------------------------------------------------------------ #
    # 建房 / 加入
    # ------------------------------------------------------------------ #
    async def create_room(self, session_id: str, name: str) -> None:
        room = Game(room_id=_room_code())
        self.rooms[room.id] = room
        await self._bind_and_join(session_id, room, name)

    async def join_room(self, session_id: str, room_id: str, name: str) -> None:
        room = self.rooms.get(room_id)
        if room is None:
            await self.send_session_error(session_id, "房间不存在")
            return
        if room.status != GameStatus.WAITING:
            await self.send_session_error(session_id, "对局进行中，暂不可加入")
            return
        if len(room.players) >= config.MAX_PLAYERS:
            await self.send_session_error(session_id, "房间已满")
            return
        await self._bind_and_join(session_id, room, name)

    async def _bind_and_join(self, session_id: str, room: Game, name: str) -> None:
        player = room.add_player(name)
        if player is None:
            await self.send_session_error(session_id, "暂时无法加入该房间")
            return
        self.player_by_session[session_id] = player.id
        self.ws_by_player[player.id] = self.sessions[session_id]
        self.room_by_player[player.id] = room.id

        await self._send(player.id, {
            "type": P.S_JOINED,
            "data": {"player_id": player.id, "room_id": room.id},
        })
        await self._broadcast_room_state(room)

    # ------------------------------------------------------------------ #
    # 消息分发
    # ------------------------------------------------------------------ #
    async def dispatch(self, session_id: str, msg: dict) -> None:
        mtype = msg.get("type")
        data = msg.get("data") or {}

        if mtype == P.C_CREATE_ROOM:
            await self.create_room(session_id, data.get("name", "玩家"))
            return
        if mtype == P.C_JOIN_ROOM:
            await self.join_room(session_id, data.get("room_id"), data.get("name", "玩家"))
            return
        if mtype == P.C_RECONNECT:
            await self.reconnect(session_id, data.get("player_id"), data.get("room_id"))
            return

        player_id = self.player_by_session.get(session_id)
        if not player_id:
            await self._send_session_error(session_id, "请先创建或加入房间")
            return
        room = self._room(player_id)
        if room is None:
            await self._send_session_error(session_id, "房间不存在")
            return

        events: list[dict] = []
        if mtype == P.C_START_GAME:
            events = room.start()
            if not events:
                await self._send(player_id, self._error("当前无法开局（需未开局且人数 2–6）"))
                return
        elif mtype == P.C_DRAW:
            events = room.draw(player_id)
        elif mtype == P.C_PLAY_CARD:
            events = room.play_card(player_id, data.get("card_id"))
        elif mtype == P.C_CHOOSE_TARGET:
            events = room.choose_target(player_id, data.get("target_id"))
        elif mtype == P.C_GIVE_CARD:
            events = room.give_card(player_id, data.get("card_id"))
        elif mtype == P.C_DEFUSE_PLACE:
            events = room.defuse_place(player_id, data.get("position", "random"))
        else:
            await self._send(player_id, self._error(f"未知消息类型：{mtype}"))
            return

        if events:
            await self._apply_events(room, events)

    # ------------------------------------------------------------------ #
    # 事件下发与状态同步
    # ------------------------------------------------------------------ #
    async def _apply_events(self, room: Game, events: list[dict]) -> None:
        spec = self._timeout_spec(room)
        room.deadline = time.time() + spec[0] if spec else None

        for evt in events:
            await self._send_event(room, evt)
        await self._broadcast_room_state(room)
        await self._send_hands(room)
        self._arm_timer(room, spec)
        if any(e["type"] == P.S_GAME_OVER for e in events):
            asyncio.create_task(self._reset_after(room))

    async def _reset_after(self, room: Game) -> None:
        await asyncio.sleep(6)
        if room.id in self.rooms and room.status == GameStatus.FINISHED:
            room.reset_to_waiting()
            for p in list(room.players):
                if not p.is_connected:
                    self._remove_player(room, p.id)
            if not room.players:
                self.rooms.pop(room.id, None)
                return
            await self._broadcast_room_state(room)

    async def _send_event(self, room: Game, evt: dict) -> None:
        mtype = evt["type"]
        data = dict(evt.get("data") or {})

        # 为需要倒计时的消息注入绝对 deadline（统一取自 room.deadline）
        if mtype in (P.S_TURN_START, P.S_DEFUSE_REQUIRED, P.S_GIFT_PROMPT):
            data["deadline"] = room.deadline

        if evt["scope"] == "all":
            rids = [p.id for p in room.players if p.is_connected]
        else:
            rids = [r for r in (evt.get("rids") or []) if self.ws_by_player.get(r)]

        for rid in rids:
            await self._send(rid, {"type": mtype, "data": data})

    async def _broadcast_room_state(self, room: Game) -> None:
        data = room.public_room_state()
        for p in room.players:
            if p.is_connected:
                await self._send(p.id, {"type": P.S_ROOM_STATE, "data": data})

    async def _send_hands(self, room: Game) -> None:
        for p in room.players:
            if p.is_connected and not p.is_out:
                await self._send(p.id, {
                    "type": P.S_YOUR_HAND,
                    "data": {"hand": [c.to_front() for c in p.hand]},
                })

    # ------------------------------------------------------------------ #
    # 超时布防
    # ------------------------------------------------------------------ #
    def _timeout_spec(self, room: Game) -> Optional[tuple[float, str]]:
        if room.status != GameStatus.PLAYING:
            return None
        p = room.pending
        if p is not None:
            if p.kind == PendingType.DEFUSE:
                return config.DEFUSE_TIMEOUT, "defuse"
            if p.kind == PendingType.GIVE_CARD:
                return config.DEMAND_TIMEOUT, "give"
            if p.kind == PendingType.CHOOSE_TARGET:
                return config.ACTION_TIMEOUT, "target"
            return None
        if room.current_player_id:
            return config.ACTION_TIMEOUT, "action"
        return None

    def _arm_timer(self, room: Game, spec) -> None:
        if spec is None:
            self.timers.bump(room.id)  # 使旧回调失效
            return
        delay = max(0.0, room.deadline - time.time()) if room.deadline is not None else spec[0]
        gen = self.timers.bump(room.id)
        self.timers.schedule(room.id, gen, delay, lambda: self._on_timeout(room.id, spec[1]))

    async def _on_timeout(self, room_id: str, action: str) -> None:
        room = self.rooms.get(room_id)
        if room is None:
            return
        events: list[dict] = []
        if action == "defuse":
            events = room.defuse_timeout()
        elif action == "give":
            events = room.give_card_timeout()
        elif action == "target":
            events = room.choose_target_timeout()
        elif action == "action":
            pid = room.current_player_id
            if pid:
                events = room.draw(pid)
        if events:
            await self._apply_events(room, events)

    # ------------------------------------------------------------------ #
    # 发送底层
    # ------------------------------------------------------------------ #
    def _room(self, player_id: str) -> Optional[Game]:
        rid = self.room_by_player.get(player_id)
        return self.rooms.get(rid) if rid else None

    def _error(self, message: str) -> dict:
        return {"type": P.S_ERROR, "data": {"message": message}}

    async def send_session_error(self, session_id: str, message: str) -> None:
        ws = self.sessions.get(session_id)
        if ws:
            try:
                await ws.send_text(json.dumps(self._error(message), ensure_ascii=False))
            except Exception:
                pass

    async def _send(self, player_id: str, payload: dict) -> None:
        ws = self.ws_by_player.get(player_id)
        if ws:
            try:
                await ws.send_text(json.dumps(payload, ensure_ascii=False))
            except Exception:
                pass
"""RoomManager 掉线 / 重连 / 宽限清理 行为测试（异步）。"""
import asyncio
import unittest

from app import config
from app.models.game import GameStatus
from app.services.room_manager import RoomManager


class FakeWS:
    def __init__(self) -> None:
        self.sent: list[str] = []

    async def send_text(self, text: str) -> None:
        self.sent.append(text)


class TestRoomManager(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.rm = RoomManager()

    async def asyncTearDown(self) -> None:
        for task in self.rm.offline_timers.values():
            task.cancel()

    async def _create(self) -> tuple[FakeWS, str, object, str]:
        ws = FakeWS()
        sid = "s1"
        await self.rm.register_session(sid, ws)
        await self.rm.create_room(sid, "Alice")
        room = next(iter(self.rm.rooms.values()))
        pid = room.players[0].id
        return ws, sid, room, pid

    async def test_lobby_disconnect_then_reconnect_restores(self) -> None:
        config.LOBBY_OFFLINE_GRACE = 5.0
        _ws1, s1, room, pid = await self._create()
        await self.rm.unregister(s1)

        player = room.get_player(pid)
        self.assertFalse(player.is_connected)
        self.assertIn(pid, [p.id for p in room.players])

        ws2 = FakeWS()
        s2 = "s2"
        await self.rm.register_session(s2, ws2)
        await self.rm.reconnect(s2, pid, room.id)

        self.assertTrue(player.is_connected)
        self.assertIs(self.rm.ws_by_player[pid], ws2)
        self.assertEqual(self.rm.player_by_session[s2], pid)

    async def test_lobby_grace_expires_removes_player(self) -> None:
        config.LOBBY_OFFLINE_GRACE = 0.01
        _ws1, s1, room, pid = await self._create()
        await self.rm.unregister(s1)
        await asyncio.sleep(0.05)

        self.assertIsNone(room.get_player(pid))
        self.assertNotIn(pid, self.rm.room_by_player)
        self.assertNotIn(room.id, self.rm.rooms)

    async def test_finished_disconnect_removes_immediately(self) -> None:
        _ws1, s1, room, pid = await self._create()
        room.status = GameStatus.FINISHED
        await self.rm.unregister(s1)

        self.assertIsNone(room.get_player(pid))
        self.assertNotIn(pid, self.rm.room_by_player)

    async def test_playing_disconnect_retains(self) -> None:
        _ws1, s1, room, pid = await self._create()
        room.status = GameStatus.PLAYING
        await self.rm.unregister(s1)

        player = room.get_player(pid)
        self.assertIsNotNone(player)
        self.assertFalse(player.is_connected)

    async def test_stale_unregister_ignored_after_reconnect(self) -> None:
        ws1, s1, room, pid = await self._create()

        ws2 = FakeWS()
        s2 = "s2"
        await self.rm.register_session(s2, ws2)
        await self.rm.reconnect(s2, pid, room.id)

        await self.rm.unregister(s1)  # 旧连接的 finally 触发

        self.assertTrue(room.get_player(pid).is_connected)
        self.assertIs(self.rm.ws_by_player[pid], ws2)


if __name__ == "__main__":
    unittest.main()
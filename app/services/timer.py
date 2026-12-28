"""回合 / 阶段超时调度（asyncio）。

按 room_id 维护一个自增代次号（generation），每次重新布防时递增；
过期回调苏醒后先校验代次，只有「仍是最新一代」才真正执行，从而天然实现
幂等取消，避免甩锅叠加、掉线重连、多阶段切换时出现重复推进。
"""
import asyncio
from typing import Callable


class TimeoutScheduler:
    def __init__(self) -> None:
        self._gen: dict[str, int] = {}

    def bump(self, room_id: str) -> int:
        """使该房间旧回调全部失效，并返回新代次。"""
        g = self._gen.get(room_id, 0) + 1
        self._gen[room_id] = g
        return g

    def is_current(self, room_id: str, gen: int) -> bool:
        return self._gen.get(room_id) == gen

    def schedule(self, room_id: str, gen: int, delay: float, callback: Callable) -> None:
        async def _run() -> None:
            await asyncio.sleep(delay)
            if not self.is_current(room_id, gen):
                return
            await callback()

        asyncio.create_task(_run())
"""玩家模型。"""
import uuid
from pydantic import BaseModel, Field

from .cards import Card, CardType


class Player(BaseModel):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    name: str
    hand: list[Card] = Field(default_factory=list)
    is_connected: bool = True
    is_out: bool = False

    @property
    def hand_count(self) -> int:
        return len(self.hand)

    @property
    def has_defuse(self) -> bool:
        return any(c.type == CardType.DEFUSE for c in self.hand)

    def to_public(self) -> dict:
        """对外公开信息（不含手牌内容）。"""
        return {
            "id": self.id,
            "name": self.name,
            "hand_count": self.hand_count,
            "is_connected": self.is_connected,
            "is_out": self.is_out,
        }
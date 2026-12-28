"""卡牌类型与卡牌实例模型。"""
import uuid
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class Zone(str, Enum):
    DRAW_PILE = "draw_pile"
    DISCARD_PILE = "discard_pile"
    HAND = "hand"


class CardType(str, Enum):
    BOMB = "bomb"                  # 炸弹
    REVERSE = "reverse"            # 转向
    SWAP = "swap"                  # 交换
    DEMAND = "demand"              # 索要
    DEFLECT = "deflect"            # 甩锅
    DEFLECT_PRO = "deflect_pro"    # 甩锅Pro
    DEFUSE = "defuse"              # 拆除
    DRAW_BOTTOM = "draw_bottom"    # 抽底
    PREDICT = "predict"            # 预言
    SHUFFLE = "shuffle"            # 洗牌
    PEEK = "peek"                  # 透视
    SKIP = "skip"                  # 跳过


# 初始牌库中各类卡牌的数量（合计 54 张）
CARD_COUNTS: dict[CardType, int] = {
    CardType.BOMB: 5,
    CardType.REVERSE: 5,
    CardType.SWAP: 3,
    CardType.DEMAND: 4,
    CardType.DEFLECT: 5,
    CardType.DEFLECT_PRO: 3,
    CardType.DEFUSE: 7,
    CardType.DRAW_BOTTOM: 3,
    CardType.PREDICT: 4,
    CardType.SHUFFLE: 4,
    CardType.PEEK: 4,
    CardType.SKIP: 7,
}

TOTAL_CARDS = sum(CARD_COUNTS.values())  # 54


class Card(BaseModel):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    type: CardType
    zone: Zone = Zone.DRAW_PILE
    owner_id: Optional[str] = None

    def to_front(self) -> dict:
        """发送给前端的最小卡牌描述（不泄露牌堆顺序）。"""
        return {"id": self.id, "type": self.type.value}
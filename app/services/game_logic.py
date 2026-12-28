"""纯规则 / 纯函数工具，不持有任何游戏状态，供 Game 状态机调用。"""
import random
from typing import List

from app.models.cards import Card, CardType


def insert_bomb_at(cards: List[Card], card: Card, position: str) -> None:
    """按玩家选择把炸弹放回牌堆。position: top/2nd/3rd/bottom/random。"""
    if position == "top":
        cards.insert(0, card)
    elif position == "2nd":
        cards.insert(min(1, len(cards)), card)
    elif position == "3rd":
        cards.insert(min(2, len(cards)), card)
    elif position == "bottom":
        cards.append(card)
    else:  # random
        insert_random(cards, card)


def insert_random(cards: List[Card], card: Card) -> None:
    idx = random.randint(0, len(cards))
    cards.insert(idx, card)


def nearest_bomb_position(draw_pile: List[Card]) -> int:
    """牌堆从顶部起，最近一张炸弹的位置（1-based）。牌堆恒含炸弹。"""
    for i, c in enumerate(draw_pile, start=1):
        if c.type == CardType.BOMB:
            return i
    return 0
"""游戏状态机与规则调度。

所有牌序、手牌、回合、胜负判定均在服务端（本类）权威完成。
方法统一返回「事件」列表，供 WS 层区分全局 / 私有下发：
    {"scope": "all"|"private", "rids": [player_id,...]|None, "type": str, "data": dict}
其中 rids=None 表示发给所有玩家。
"""
import random
from dataclasses import dataclass
from enum import Enum
from typing import Optional

from app.models.cards import Card, CardType, Zone, CARD_COUNTS
from app.models.player import Player
from app.services.game_logic import insert_bomb_at, insert_random, nearest_bomb_position


class GameStatus(str, Enum):
    WAITING = "waiting"
    PLAYING = "playing"
    FINISHED = "finished"


class PendingType(str, Enum):
    CHOOSE_TARGET = "choose_target"   # 等待选目标（交换/索要/甩锅/甩锅Pro）
    GIVE_CARD = "give_card"           # 索要：等待目标赠牌
    DEFUSE = "defuse"                 # 拆除：等待放回位置


@dataclass
class PendingAction:
    kind: PendingType
    actor_id: str                    # 发起者
    card_id: str
    card_type: CardType
    target_id: Optional[str] = None  # 已选定的目标（GIVE_CARD / 交换即时结算用）


def _all(msg_type: str, data: dict) -> dict:
    return {"scope": "all", "rids": None, "type": msg_type, "data": data}


def _priv(rids, msg_type: str, data: dict) -> dict:
    if isinstance(rids, str):
        rids = [rids]
    return {"scope": "private", "rids": list(rids), "type": msg_type, "data": data}


class Game:
    def __init__(self, room_id: str):
        self.id = room_id
        self.status: GameStatus = GameStatus.WAITING
        self.players: list[Player] = []
        self.draw_pile: list[Card] = []
        self.discard_pile: list[Card] = []
        self.direction: int = 1                    # +1 正序 / -1 倒序
        self.turn_index: int = 0
        self.remaining_rounds: int = 1             # 当前行动者待执行的连续回合数
        self.current_player_id: Optional[str] = None
        self.pending: Optional[PendingAction] = None
        self.winner_id: Optional[str] = None
        self.deadline: Optional[float] = None      # 当前阶段绝对截止时间（秒级 Unix 时间戳）

    # ------------------------------------------------------------------ #
    # 成员管理
    # ------------------------------------------------------------------ #
    def add_player(self, name: str) -> Optional[Player]:
        if self.status != GameStatus.WAITING:
            return None
        player = Player(name=name)
        self.players.append(player)
        return player

    def get_player(self, pid: str) -> Optional[Player]:
        for p in self.players:
            if p.id == pid:
                return p
        return None

    def remove_player(self, pid: str) -> Optional[Player]:
        for i, p in enumerate(self.players):
            if p.id == pid:
                return self.players.pop(i)
        return None

    def active_players(self) -> list[Player]:
        return [p for p in self.players if not p.is_out]

    @property
    def current_player(self) -> Optional[Player]:
        return self.get_player(self.current_player_id) if self.current_player_id else None

    def public_room_state(self) -> dict:
        return {
            "id": self.id,
            "status": self.status.value,
            "players": [p.to_public() for p in self.players],
            "direction": self.direction,
            "current_player_id": self.current_player_id,
            "remaining_rounds": self.remaining_rounds,
            "can_start": (
                self.status == GameStatus.WAITING and
                2 <= len(self.players) <= 6
            ),
            "draw_pile_count": len(self.draw_pile),
            "discard_top": self.discard_pile[-1].to_front() if self.discard_pile else None,
            "winner_id": self.winner_id,
        }

    # ------------------------------------------------------------------ #
    # 开局
    # ------------------------------------------------------------------ #
    def start(self) -> list[dict]:
        if self.status != GameStatus.WAITING:
            return []
        if not (2 <= len(self.players) <= 6):
            return []

        self._build_and_deal()
        self.status = GameStatus.PLAYING
        self.direction = 1
        self.turn_index = 0
        self.remaining_rounds = 1
        self.current_player_id = self.players[0].id
        self.pending = None
        self.winner_id = None

        events = [
            _all("game_start", {
                "room_id": self.id,
                "players": [p.to_public() for p in self.players],
                "draw_pile_count": len(self.draw_pile),
                "discard_top": self.discard_pile[-1].to_front() if self.discard_pile else None,
            }),
            _all("turn_start", {"player_id": self.current_player_id, "rounds": self.remaining_rounds}),
        ]
        return events

    def _build_and_deal(self) -> None:
        all_cards: list[Card] = []
        for ctype, count in CARD_COUNTS.items():
            for _ in range(count):
                all_cards.append(Card(type=ctype))
        random.shuffle(all_cards)

        # 每位玩家发 1 张拆除 + 4 张普通牌（不含炸弹），共 5 张
        defuses = [c for c in all_cards if c.type == CardType.DEFUSE]
        actions = [c for c in all_cards if c.type != CardType.DEFUSE and c.type != CardType.BOMB]
        bombs = [c for c in all_cards if c.type == CardType.BOMB]
        for p in self.players:
            c = defuses.pop()
            c.zone = Zone.HAND
            c.owner_id = p.id
            p.hand.append(c)
            for _ in range(4):
                c = actions.pop()
                c.zone = Zone.HAND
                c.owner_id = p.id
                p.hand.append(c)

        # 剩余普通牌 + 全部炸弹 + 多余拆除 洗入摸牌堆
        self.draw_pile = actions + bombs + defuses
        random.shuffle(self.draw_pile)
        self.discard_pile = []

    # ------------------------------------------------------------------ #
    # 行动：抽牌
    # ------------------------------------------------------------------ #
    def draw(self, pid: str) -> list[dict]:
        if not self._is_current(pid) or self.pending is not None:
            return []
        if not self.draw_pile:
            return []

        card = self._take_top()
        return self._resolve_draw(pid, card)

    def draw_bottom(self, pid: str) -> list[dict]:
        """「抽底」主动出牌后的结算。"""
        if not self.draw_pile:
            return [self._end_turn()]

        card = self.draw_pile.pop()
        card.zone = Zone.HAND
        card.owner_id = pid
        self.get_player(pid).hand.append(card)

        if card.type == CardType.BOMB:
            events = [
                _all("bomb_drawn", {}),
                _priv(pid, "bomb_alert", {"card": card.to_front()}),
            ]
            return events + self._enter_defuse(pid, card)
        events = [_priv(pid, "draw_result", {"card": card.to_front()})]
        events.append(self._end_turn())
        return events

    def _take_top(self) -> Card:
        card = self.draw_pile.pop(0)
        return card

    def _resolve_draw(self, pid: str, card: Card) -> list[dict]:
        events: list[dict] = []
        if card.type == CardType.BOMB:
            # 炸弹不进手牌，直接进入拆除判定
            card.zone = Zone.DRAW_PILE  # 占位，实际回牌堆/出局
            events.append(_all("bomb_drawn", {}))                       # 全局：音效触发（不暴露是谁）
            events.append(_priv(pid, "bomb_alert", {"card": card.to_front()}))
            return events + self._enter_defuse(pid, card)

        card.zone = Zone.HAND
        card.owner_id = pid
        self.get_player(pid).hand.append(card)
        events.append(_priv(pid, "draw_result", {"card": card.to_front()}))
        events.append(self._end_turn())
        return events

    # ------------------------------------------------------------------ #
    # 拆除判定
    # ------------------------------------------------------------------ #
    def _enter_defuse(self, pid: str, bomb: Card) -> list[dict]:
        player = self.get_player(pid)
        has_defuse = any(c.type == CardType.DEFUSE for c in player.hand)
        self.pending = PendingAction(
            kind=PendingType.DEFUSE,
            actor_id=pid,
            card_id=bomb.id,
            card_type=CardType.BOMB,
        )
        if not has_defuse:
            return self._eliminate(player, bomb)
        return [_priv(pid, "defuse_required", {"has_defuse": True})]

    def defuse_place(self, pid: str, position: str) -> list[dict]:
        if self.pending is None or self.pending.kind != PendingType.DEFUSE:
            return []
        if self.pending.actor_id != pid:
            return []

        player = self.get_player(pid)
        # 找出玩家的一张拆除
        defuse = next((c for c in player.hand if c.type == CardType.DEFUSE), None)
        if defuse is None:
            return self._eliminate(player, self._make_bomb())

        # 移除拆除进弃牌堆
        player.hand.remove(defuse)
        defuse.zone = Zone.DISCARD_PILE
        defuse.owner_id = None
        self.discard_pile.append(defuse)

        # 炸弹放回牌堆
        bomb = self._make_bomb()
        bomb.zone = Zone.DRAW_PILE
        bomb.owner_id = None
        insert_bomb_at(self.draw_pile, bomb, position)

        self.pending = None
        events = [
            _all("card_played", {"player_id": pid, "card": defuse.to_front()}),
            _all("discard_update", {"discard_top": self.discard_pile[-1].to_front()}),
        ]
        events.append(self._end_turn())
        return events

    def defuse_timeout(self) -> list[dict]:
        """拆除判定超时 → 出局。"""
        if self.pending is None or self.pending.kind != PendingType.DEFUSE:
            return []
        player = self.get_player(self.pending.actor_id)
        return self._eliminate(player, self._make_bomb())

    # ------------------------------------------------------------------ #
    # 出牌
    # ------------------------------------------------------------------ #
    def play_card(self, pid: str, card_id: str) -> list[dict]:
        if not self._is_current(pid) or self.pending is not None:
            return []
        player = self.get_player(pid)
        card = next((c for c in player.hand if c.id == card_id), None)
        if card is None:
            return []
        if card.type == CardType.DEFUSE:
            # 拆除仅能被动使用
            return []

        self._discard_from_hand(player, card)
        events = [
            _all("card_played", {"player_id": pid, "card": card.to_front()}),
            _all("discard_update", {"discard_top": card.to_front()}),
        ]

        ctype = card.type
        if ctype == CardType.REVERSE:
            self.direction *= -1
            events.append(self._end_turn())
            return events
        if ctype == CardType.SKIP:
            events.append(self._end_turn())
            return events
        if ctype == CardType.SWAP:
            self.pending = PendingAction(PendingType.CHOOSE_TARGET, pid, card.id, ctype)
            return events
        if ctype == CardType.DEMAND:
            self.pending = PendingAction(PendingType.CHOOSE_TARGET, pid, card.id, ctype)
            return events
        if ctype in (CardType.DEFLECT, CardType.DEFLECT_PRO):
            self.pending = PendingAction(PendingType.CHOOSE_TARGET, pid, card.id, ctype)
            return events
        if ctype == CardType.DRAW_BOTTOM:
            return events + self.draw_bottom(pid)
        if ctype == CardType.PREDICT:
            pos = nearest_bomb_position(self.draw_pile)
            events.append(_priv(pid, "predict_result", {"position": pos}))
            events.append(self._end_turn())
            return events
        if ctype == CardType.SHUFFLE:
            random.shuffle(self.draw_pile)
            events.append(_all("deck_shuffled", {}))
            events.append(self._end_turn())
            return events
        if ctype == CardType.PEEK:
            top = [c.to_front() for c in self.draw_pile[:3]]
            events.append(_priv(pid, "peek_result", {"cards": top}))
            events.append(self._end_turn())
            return events

        # 未知类型按普通出牌收尾
        events.append(self._end_turn())
        return events

    # ------------------------------------------------------------------ #
    # 选择目标（交换/索要/甩锅/甩锅Pro）
    # ------------------------------------------------------------------ #
    def choose_target(self, pid: str, target_id: str) -> list[dict]:
        if self.pending is None or self.pending.kind != PendingType.CHOOSE_TARGET:
            return []
        if self.pending.actor_id != pid:
            return []
        target = self.get_player(target_id)
        if target is None or target.is_out:
            return []

        ctype = self.pending.card_type
        self.pending.target_id = target_id

        if ctype == CardType.SWAP:
            if target_id == pid:
                return []
            events = self._swap_hands(pid, target_id)
        elif ctype == CardType.DEMAND:
            # 索要进入赠牌等待，pending 由 _start_gift 接管，不能在此清空
            return self._start_gift(pid, target_id)
        elif ctype in (CardType.DEFLECT, CardType.DEFLECT_PRO):
            events = self._apply_deflect(pid, target_id)
        else:
            events = []

        self.pending = None
        return events

    def choose_target_timeout(self) -> list[dict]:
        """选目标超时 → 随机选择一个合法目标。"""
        if self.pending is None or self.pending.kind != PendingType.CHOOSE_TARGET:
            return []
        pid = self.pending.actor_id
        ctype = self.pending.card_type
        candidates = [p for p in self.players if not p.is_out]
        if ctype == CardType.SWAP:
            candidates = [p for p in candidates if p.id != pid]
        if not candidates:
            # 无合法目标，当作本轮作废
            self.pending = None
            return [self._end_turn()]

        target = random.choice(candidates)
        self.pending.target_id = target.id

        if ctype == CardType.SWAP:
            events = self._swap_hands(pid, target.id)
        elif ctype == CardType.DEMAND:
            # 同上：pending 交由 _start_gift 接管
            return self._start_gift(pid, target.id)
        else:
            events = self._apply_deflect(pid, target.id)

        self.pending = None
        return events

    def _swap_hands(self, a_id: str, b_id: str) -> list[dict]:
        a, b = self.get_player(a_id), self.get_player(b_id)
        a.hand, b.hand = b.hand, a.hand
        for c in a.hand:
            c.owner_id = a_id
            c.zone = Zone.HAND
        for c in b.hand:
            c.owner_id = b_id
            c.zone = Zone.HAND
        events = [_all("card_played_done", {"player_id": a_id, "action": "swap"})]
        events.append(self._end_turn())
        return events

    def _start_gift(self, pid: str, target_id: str) -> list[dict]:
        target = self.get_player(target_id)
        # 仅一张则自动赠送
        if target.hand_count == 1:
            return self._give_card(target_id, target.hand[0].id)
        self.pending = PendingAction(
            PendingType.GIVE_CARD, pid, self.pending.card_id, CardType.DEMAND, target_id
        )
        return [_priv(target_id, "gift_prompt", {"from_id": pid})]

    def give_card(self, pid: str, card_id: str) -> list[dict]:
        if self.pending is None or self.pending.kind != PendingType.GIVE_CARD:
            return []
        if self.pending.target_id != pid:
            return []
        return self._give_card(pid, card_id)

    def give_card_timeout(self) -> list[dict]:
        """索要超时 → 随机抽取一张赠予。"""
        if self.pending is None or self.pending.kind != PendingType.GIVE_CARD:
            return []
        target = self.get_player(self.pending.target_id)
        if not target or not target.hand:
            self.pending = None
            return [self._end_turn()]
        card = random.choice(target.hand)
        return self._give_card(target.id, card.id)

    def _give_card(self, giver_id: str, card_id: str) -> list[dict]:
        giver = self.get_player(giver_id)
        actor_id = self.pending.actor_id
        card = next((c for c in giver.hand if c.id == card_id), None)
        if card is None:
            return []

        giver.hand.remove(card)
        receiver = self.get_player(actor_id)
        card.owner_id = actor_id
        card.zone = Zone.HAND
        receiver.hand.append(card)

        self.pending = None
        events = [
            _priv([giver_id, actor_id], "gift_result", {
                "from_id": giver_id, "to_id": actor_id, "card": card.to_front(),
            }),
        ]
        events.append(self._end_turn())
        return events

    def _apply_deflect(self, pid: str, target_id: str) -> list[dict]:
        target = self.get_player(target_id)
        extra = 1 if self.pending.card_type == CardType.DEFLECT else 2
        carry = self.remaining_rounds - 1
        new_rounds = carry + extra

        self.current_player_id = target.id
        self.turn_index = self.players.index(target)
        self.remaining_rounds = new_rounds

        events = [_all("card_played_done", {"player_id": pid, "action": self.pending.card_type.value})]
        events.append(self._turn_start_evt())
        return events

    # ------------------------------------------------------------------ #
    # 回合推进
    # ------------------------------------------------------------------ #
    def _is_current(self, pid: str) -> bool:
        return (
            self.status == GameStatus.PLAYING
            and self.pending is None
            and self.current_player_id == pid
        )

    def _discard_from_hand(self, player: Player, card: Card) -> None:
        player.hand.remove(card)
        card.zone = Zone.DISCARD_PILE
        card.owner_id = None
        self.discard_pile.append(card)

    def _end_turn(self) -> dict:
        """普通行动收尾：消耗 1 回合，同玩家继续或推进下一家。"""
        self.remaining_rounds -= 1
        if self.remaining_rounds > 0:
            return _all("turn_start", {"player_id": self.current_player_id, "rounds": self.remaining_rounds})
        return self._advance_next()

    def _advance_next(self) -> dict:
        """按方向推进到下一个未出局玩家。"""
        alive = self.active_players()
        if len(alive) <= 1:
            self._finish(alive[0].id if alive else self.current_player_id)
            return _all("game_over", {"winner_id": self.winner_id})

        cur = self.turn_index
        nxt = None
        step = self.direction
        for _ in range(len(self.players) + 1):
            cur = (cur + step) % len(self.players)
            if self.players[cur].id in {p.id for p in alive}:
                nxt = cur
                break
        if nxt is None:
            nxt = self.turn_index

        self.turn_index = nxt
        self.current_player_id = self.players[nxt].id
        self.remaining_rounds = 1
        self._advance_skips_disconnected()
        return _all("turn_start", {"player_id": self.current_player_id, "rounds": self.remaining_rounds})

    def _advance_skips_disconnected(self) -> None:
        """掉线玩家不阻止推进，但保留其座位；此处不额外跳过（超时机制兜底）。"""
        pass

    def _turn_start_evt(self) -> dict:
        return _all("turn_start", {"player_id": self.current_player_id, "rounds": self.remaining_rounds})

    # ------------------------------------------------------------------ #
    # 出局与胜负
    # ------------------------------------------------------------------ #
    def _make_bomb(self) -> Card:
        return Card(type=CardType.BOMB, zone=Zone.DRAW_PILE)

    def _eliminate(self, player: Player, bomb: Card) -> list[dict]:
        player.is_out = True
        # 手牌全部公开弃入弃牌堆
        for c in list(player.hand):
            player.hand.remove(c)
            c.zone = Zone.DISCARD_PILE
            c.owner_id = None
            self.discard_pile.append(c)
        # 炸弹回到牌堆（随机插入，保持循环）
        bomb.zone = Zone.DRAW_PILE
        bomb.owner_id = None
        insert_random(self.draw_pile, bomb)
        self.pending = None

        events = [_all("player_out", {"player_id": player.id, "name": player.name})]
        if self.discard_pile:
            events.append(_all("discard_update", {"discard_top": self.discard_pile[-1].to_front()}))
        alive = self.active_players()
        if len(alive) <= 1:
            self._finish(alive[0].id if alive else self.current_player_id)
            events.append(_all("game_over", {"winner_id": self.winner_id}))
            return events
        events.append(self._advance_next())
        return events

    def _finish(self, winner_id: str) -> None:
        self.status = GameStatus.FINISHED
        self.winner_id = winner_id
        self.current_player_id = None
        self.pending = None
        self.deadline = None

    def reset_to_waiting(self) -> None:
        """对局结束后回到可再次加入/开局的排队态。"""
        self.status = GameStatus.WAITING
        self.draw_pile = []
        self.discard_pile = []
        self.direction = 1
        self.turn_index = 0
        self.remaining_rounds = 1
        self.current_player_id = None
        self.pending = None
        self.winner_id = None
        self.deadline = None
        for p in self.players:
            p.hand = []
            p.is_out = False
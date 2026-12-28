"""规则逻辑单测：牌堆初始化、拆除分配、方向切换、甩锅累加、炸弹链路。"""
import unittest

from app.models.cards import Card, CardType
from app.models.game import Game, GameStatus, PendingAction, PendingType


def bomb_count(game: Game) -> int:
    return sum(1 for c in game.draw_pile if c.type is CardType.BOMB)


class TestGameLogic(unittest.TestCase):
    def _started(self, n: int = 2) -> Game:
        g = Game("room")
        for i in range(n):
            g.add_player(f"P{i}")
        g.start()
        return g

    def test_deck_init_counts(self):
        g = self._started(2)
        self.assertEqual(g.status, GameStatus.PLAYING)
        self.assertEqual(len(g.draw_pile), 54 - 5 * 2)
        self.assertTrue(all(len(p.hand) == 5 for p in g.players))
        self.assertTrue(all(sum(1 for c in p.hand if c.type is CardType.DEFUSE) == 1 for p in g.players))
        self.assertEqual(bomb_count(g), 5)

    def test_reverse_flips_direction(self):
        g = self._started(2)
        d0 = g.direction
        p = g.current_player
        rev = Card(type=CardType.REVERSE)
        p.hand.append(rev)
        evs = g.play_card(p.id, rev.id)
        self.assertEqual(g.direction, -d0)
        self.assertIn("turn_start", [e["type"] for e in evs])

    def test_deflect_accumulation(self):
        g = Game("r")
        a = g.add_player("A")
        b = g.add_player("B")
        c = g.add_player("C")
        g.status = GameStatus.PLAYING
        g.current_player_id = a.id
        g.turn_index = 0
        g.remaining_rounds = 1
        g.direction = 1

        g.pending = PendingAction(PendingType.CHOOSE_TARGET, a.id, "x", CardType.DEFLECT_PRO)
        g.choose_target(a.id, b.id)
        self.assertEqual(g.remaining_rounds, 2)
        self.assertEqual(g.current_player_id, b.id)

        g.pending = PendingAction(PendingType.CHOOSE_TARGET, b.id, "y", CardType.DEFLECT)
        g.choose_target(b.id, c.id)
        self.assertEqual(g.remaining_rounds, 2)
        self.assertEqual(g.current_player_id, c.id)

    def test_bomb_no_defuse_eliminates(self):
        g = self._started(2)
        x = g.players[0]
        bomb = next(c for c in g.draw_pile if c.type is CardType.BOMB)
        g.draw_pile.remove(bomb)
        g.draw_pile.insert(0, bomb)
        x.hand = []  # 移除初始拆除，模拟无拆除
        evs = g.draw(x.id)
        self.assertTrue(x.is_out)
        self.assertIn("game_over", [e["type"] for e in evs])
        self.assertEqual(bomb_count(g), 5)

    def test_defuse_maintains_bomb_count(self):
        g = self._started(2)
        x = g.players[0]
        bomb = next(c for c in g.draw_pile if c.type is CardType.BOMB)
        g.draw_pile.remove(bomb)
        g.draw_pile.insert(0, bomb)
        evs = g.draw(x.id)
        self.assertIn("defuse_required", [e["type"] for e in evs])
        self.assertEqual(g.pending.kind, PendingType.DEFUSE)
        evs2 = g.defuse_place(x.id, "bottom")
        self.assertEqual(bomb_count(g), 5)
        self.assertEqual(len(x.hand), 4)  # 用掉一张拆除，剩 4 张普通牌


    def test_remove_player(self):
        g = Game("r")
        a = g.add_player("A")
        b = g.add_player("B")
        removed = g.remove_player(a.id)
        self.assertEqual(removed.id, a.id)
        self.assertEqual([p.id for p in g.players], [b.id])

    def test_reset_to_waiting_does_not_remove_offline_players(self):
        g = self._started(2)
        g.status = GameStatus.FINISHED
        g.players[0].is_connected = False
        g.reset_to_waiting()
        self.assertEqual(g.status, GameStatus.WAITING)
        self.assertEqual(len(g.players), 2)   # 清理职责已上移至 RoomManager
        self.assertIsNone(g.deadline)


if __name__ == "__main__":
    unittest.main()
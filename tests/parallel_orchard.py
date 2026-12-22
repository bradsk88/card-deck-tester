"""A made-up game for battle.play_many on worker processes: its battle is a plain module-level function, in a module
that imports nothing but the battle table (a worker process imports it)."""

from card_deck_tester.battle import BattleZone
from card_deck_tester.game import Game

ZONES = [BattleZone("deck", "Deck", "pile", hidden=True, area="right"), BattleZone("hand", "Hand", "hand", line=2),
         BattleZone("front", "Front", "slot"), BattleZone("rows", "Rows", "row", line=1),
         BattleZone("compost", "Compost", "pile", area="right", line=1)]


def grove_battle(t, data):
    """Orchard's rules as a plain function, for worker processes: a tree needs data["grow"] waterings to win, and
    rain counts towards the turn's score; every card put down is played."""
    for p in (0, 1):
        t.shuffle(p)
    p = 0
    while True:
        t.next_turn(p)
        drawn = t.draw(p)
        if not drawn:
            return t.end(1 - p, f"{t.names[p]} has no cards left.")
        card, front = drawn[0], t.zone(p, "front")
        with t.step(f"{t.names[p]} plays {card.card.name}", p):
            t.played(card)
            if not front:
                t.move(card, "front")
            else:
                t.attach(card, front[0])
                t.score(1 + (card.card.id == "o-3"))
                if len(front[0].attached) >= data["grow"]:
                    return t.end(p, f"{t.names[p]}'s tree is grown.")
        p = 1 - p


class ParallelOrchard(Game):
    key, label = "orchard", "Orchard"
    battle_zones = ZONES
    run_battle = staticmethod(grove_battle)

    async def battle_data(self, cards):
        return {"grow": 3}

    async def play_battle(self, t):
        grove_battle(t, await self.battle_data([]))

"""Deckbuilder War, one battle: each player holds 3 cards; the leader plays one, the other answers, and the higher card
wins the round: its owner scores both cards' values. A card that wins goes to its owner's Won pile, one that loses to
their Out pile. A face card or Ace needs a card of its suit in your Won pile, a King needs the Queen of its suit played
before it, a Jack counts 1 more per card of its suit in your Won pile, and a 2 beats an Ace. A tie puts both cards in
the pot, and the next round's winner scores them too. A player with nothing they can lead puts their hand Out. When
the cards run out, the most points win."""

from card_deck_tester.battle import BattleZone

from .cards import RANKS, SUITS, kind, parse

HAND = 3
ZONES = [BattleZone("deck", "Deck", "pile", hidden=True, area="right"),
         BattleZone("hand", "Hand", "hand", line=2),
         BattleZone("play", "In play", "slot", main=True),
         BattleZone("pot", "Pot", "pile", area="left"),
         BattleZone("won", "Won", "pile", area="right", line=1),
         BattleZone("out", "Out", "pile", area="left", line=1)]


def suit_name(piece):
    return SUITS[parse(piece.card.id)[1]][0]


def rank(piece):
    return parse(piece.card.id)[0]


def won_of_suit(t, player, suit):
    return sum(1 for x in t.zone(player, "won") if suit_name(x) == suit)


def value(t, piece):
    """What `piece` counts for in a round: its rank, a Jack 1 more per card of its suit in its owner's Won pile."""
    base = RANKS[rank(piece)]
    if rank(piece) == "J":
        base += won_of_suit(t, piece.owner, suit_name(piece))
    return base


def why_not(t, piece, queens):
    """Why `piece` can't be played now ("" if it can): a face card or Ace needs a card of its suit won; a King needs its
    suit's Queen played first (`queens`: the suits whose Queen its owner has played)."""
    if kind(rank(piece)) == "number":
        return ""
    suit = suit_name(piece)
    if not won_of_suit(t, piece.owner, suit):
        return f"Needs a {suit[:-1]} card in your Won pile"
    if rank(piece) == "K" and suit not in queens:
        return f"Needs the Queen of {suit} played first"
    return ""


def beats(t, a, b):
    """Whether card `a` takes card `b`: the higher value, but a 2 beats an Ace."""
    if rank(a) == "2" and rank(b) == "A":
        return True
    if rank(a) == "A" and rank(b) == "2":
        return False
    return value(t, a) > value(t, b)


def ai_pick(t, playable, led):
    """The AI's card: leading, its middle one by value; answering `led`, the lowest that takes it, else its lowest."""
    by_value = sorted(playable, key=lambda x: value(t, x))
    if led is None:
        return by_value[len(by_value) // 2]
    winners = [x for x in by_value if beats(t, x, led)]
    return winners[0] if winners else by_value[0]


def pick(t, p, queens, led=None):
    """Seat `p`'s card for this round (a person picks; the AI as ai_pick), or None with nothing playable."""
    hand = t.zone(p, "hand")
    playable = [x for x in hand if not why_not(t, x, queens[p])]
    if not playable:
        return None
    prompt = "Choose a card to lead with" if led is None else f"Choose a card to answer {led.card.name}"
    choice = t.choose(p, prompt, [{"id": f"play:{x.uid}", "label": f"Play {x.card.name}", "uids": [x.uid], "plain": True,
                                   **({"off": why} if (why := why_not(t, x, queens[p])) else {})} for x in hand])
    return t.pieces[int(choice.split(":")[1])] if choice else ai_pick(t, playable, led)


def round_winner(t, led, answer, leader):
    """The seat whose card wins the round, or None for a tie (no answer: the leader wins)."""
    if answer is None or beats(t, led, answer):
        return leader
    return 1 - leader if beats(t, answer, led) else None


def put_in_play(t, piece, queens, log):
    with t.step(log, piece.owner):
        t.move(piece, "play")
        t.reveal(piece)
        t.played(piece)
        if rank(piece) == "Q":
            queens[piece.owner].add(suit_name(piece))


def value_of_round(t, played):
    """What the round's winner scores: the values of the cards played and of the pot (cards that tied before)."""
    return sum(value(t, x) for x in played + t.zone(0, "pot") + t.zone(1, "pot"))


def settle(t, played, winner, leader, points):
    """Move the round's cards: a tie puts them in the pot; else each card, the pot's too, goes to its owner's Won pile
    if its owner won, else to their Out pile. `points`: both seats' totals, the winner's already counting this round."""
    if winner is None:
        with t.step("A tie: both cards go to the pot."):
            for x in played:
                t.move(x, "pot")
        return
    pot = t.zone(0, "pot") + t.zone(1, "pot")
    scored = value_of_round(t, played)
    with t.step(f"{t.names[winner]} wins the round: {scored} points" + (" with the pot" if pot else "")
                + f" ({t.names[0]} {points[0]}, {t.names[1]} {points[1]}).", winner):
        for x in played + pot:
            t.move(x, "won" if x.owner == winner else "out")
        if winner == leader:   # a turn's score is the turn player's (Analyze charts player 0's)
            t.score(scored)


def run_battle(t, data=None):
    """One battle on table `t` (see the module's rules); a solo game (`t.solo_turns`) has player 1 play nothing."""
    for p in (0, 1):
        if not t.stacked:
            t.shuffle(p)
        t.draw(p, HAND)
    points, queens, leader = [0, 0], [set(), set()], 0
    solo = t.solo_turns
    while True:
        if solo and len(t.own_turns(0)) >= solo:
            return t.end(0, "The solo turns are done.")
        if not t.zone(0, "hand") and not t.zone(1, "hand"):
            winner = None if points[0] == points[1] else 0 if points[0] > points[1] else 1
            return t.end(winner, f"Out of cards: {points[0]} to {points[1]} points.")
        t.next_turn(leader)
        other = 1 - leader
        led = pick(t, leader, queens)
        if led is None:
            with t.step(f"{t.names[leader]} has nothing they can lead and puts their hand Out.", leader):
                for x in list(t.zone(leader, "hand")):
                    t.move(x, "out")
        else:
            put_in_play(t, led, queens, f"{t.names[leader]} leads {led.card.name}.")
            answer = None if solo else pick(t, other, queens, led)
            if answer:
                put_in_play(t, answer, queens, f"{t.names[other]} answers {answer.card.name}.")
            elif not solo:
                t.say(f"{t.names[other]} has nothing they can answer with.", other)
            winner = round_winner(t, led, answer, leader)
            if winner is not None:
                points[winner] += value_of_round(t, [x for x in (led, answer) if x])
            settle(t, [x for x in (led, answer) if x], winner, leader, points)
        if not solo:
            leader = other
        for p in (0, 1):
            t.draw(p, max(0, HAND - len(t.zone(p, "hand"))))

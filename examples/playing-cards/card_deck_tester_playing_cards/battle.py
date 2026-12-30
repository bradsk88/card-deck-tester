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


def _suit_name(piece):
    return SUITS[parse(piece.card.id)[1]][0]


def _rank(piece):
    return parse(piece.card.id)[0]


def _won_of_suit(t, player, suit):
    return sum(1 for x in t.zone(player, "won") if _suit_name(x) == suit)


def value(t, piece):
    """What `piece` counts for in a round: its rank, a Jack 1 more per card of its suit in its owner's Won pile."""
    base = RANKS[_rank(piece)]
    if _rank(piece) == "J":
        base += _won_of_suit(t, piece.owner, _suit_name(piece))
    return base


def why_not(t, piece, queens):
    """Why `piece` can't be played now ("" if it can): a face card or Ace needs a card of its suit won; a King needs its
    suit's Queen played first (`queens`: the suits whose Queen its owner has played)."""
    if kind(_rank(piece)) == "number":
        return ""
    suit = _suit_name(piece)
    if not _won_of_suit(t, piece.owner, suit):
        return f"Needs a {suit[:-1]} card in your Won pile"
    if _rank(piece) == "K" and suit not in queens:
        return f"Needs the Queen of {suit} played first"
    return ""


def beats(t, a, b):
    """Whether card `a` takes card `b`: the higher value, but a 2 beats an Ace."""
    if _rank(a) == "2" and _rank(b) == "A":
        return True
    if _rank(a) == "A" and _rank(b) == "2":
        return False
    return value(t, a) > value(t, b)


def ai_pick(t, playable, led):
    """The AI's card: leading, its middle one by value; answering `led`, the lowest that takes it, else its lowest."""
    by_value = sorted(playable, key=lambda x: value(t, x))
    if led is None:
        return by_value[len(by_value) // 2]
    winners = [x for x in by_value if beats(t, x, led)]
    return winners[0] if winners else by_value[0]


def _play_option(t, piece, queens):
    """The choice that plays `piece`, marked "off" with the reason when it can't be played now."""
    option = {"id": f"play:{piece.uid}", "label": f"Play {piece.card.name}", "uids": [piece.uid], "plain": True}
    why = why_not(t, piece, queens)
    if why:
        option["off"] = why
    return option


def _pick(t, p, queens, led=None):
    """Seat `p`'s card for this round (a person picks; the AI as ai_pick), or None with nothing playable."""
    hand = t.zone(p, "hand")
    playable = [x for x in hand if not why_not(t, x, queens[p])]
    if not playable:
        return None
    prompt = "Choose a card to lead with" if led is None else f"Choose a card to answer {led.card.name}"
    choice = t.choose(p, prompt, [_play_option(t, x, queens[p]) for x in hand])
    return t.pieces[int(choice.split(":")[1])] if choice else ai_pick(t, playable, led)


def round_winner(t, led, answer, leader):
    """The seat whose card wins the round, or None for a tie (no answer: the leader wins)."""
    if answer is None or beats(t, led, answer):
        return leader
    return 1 - leader if beats(t, answer, led) else None


def _put_in_play(t, piece, log):
    with t.step(log, piece.owner):
        t.move(piece, "play")
        t.reveal(piece)
        t.played(piece)


def _record_queen_played(queens, piece):
    """Add `piece`'s suit to its owner's played Queens when it is a Queen, so that suit's King can be played."""
    if _rank(piece) == "Q":
        queens[piece.owner].add(_suit_name(piece))


def value_of_round(t, played):
    """What the round's winner scores: the values of the cards played and of the pot (cards that tied before)."""
    return sum(value(t, x) for x in played + t.zone(0, "pot") + t.zone(1, "pot"))


def tie_to_pot(t, played):
    """A tied round: its cards wait in the pot for the next round's winner."""
    with t.step("A tie: both cards go to the pot."):
        for x in played:
            t.move(x, "pot")


def settle(t, played, winner, scored, points):
    """Move a won round's cards: each card, the pot's too, goes to its owner's Won pile if its owner won, else to their
    Out pile. `scored`: what the winner took this round; `points`: both seats' totals, the winner's counting it."""
    pot = t.zone(0, "pot") + t.zone(1, "pot")
    with t.step(f"{t.names[winner]} wins the round: {scored} points" + (" with the pot" if pot else "")
                + f" ({t.names[0]} {points[0]}, {t.names[1]} {points[1]}).", winner):
        for x in played + pot:
            t.move(x, "won" if x.owner == winner else "out")


def _deal_opening_hands(t):
    for p in (0, 1):
        if not t.stacked:
            t.shuffle(p)
        t.draw(p, HAND)


def _refill_hands(t):
    for p in (0, 1):
        t.draw(p, max(0, HAND - len(t.zone(p, "hand"))))


def _put_hand_out(t, p):
    with t.step(f"{t.names[p]} has nothing they can lead and puts their hand Out.", p):
        for x in list(t.zone(p, "hand")):
            t.move(x, "out")


def _play_round(t, leader, queens, points, solo):
    """One round: `leader` leads, the other seat answers (no one does in a solo game), then the cards settle."""
    led = _pick(t, leader, queens)
    if led is None:
        _put_hand_out(t, leader)
        return
    other = 1 - leader
    _put_in_play(t, led, f"{t.names[leader]} leads {led.card.name}.")
    _record_queen_played(queens, led)
    answer = None if solo else _pick(t, other, queens, led)
    if answer:
        _put_in_play(t, answer, f"{t.names[other]} answers {answer.card.name}.")
        _record_queen_played(queens, answer)
    elif not solo:
        t.say(f"{t.names[other]} has nothing they can answer with.", other)
    played = [x for x in (led, answer) if x]
    winner = round_winner(t, led, answer, leader)
    if winner is None:
        tie_to_pot(t, played)
        return
    scored = value_of_round(t, played)
    points[winner] += scored
    settle(t, played, winner, scored, points)
    if winner == leader:   # Table.score credits the turn's player, the leader; the other seat's win scores no turn
        t.score(scored)


def _points_leader(points):
    """The seat with more points, or None for a draw."""
    if points[0] == points[1]:
        return None
    return 0 if points[0] > points[1] else 1


def run_battle(t, data=None):
    """One battle on table `t` (see the module's rules); a solo game (`t.solo_turns`) has player 1 play nothing."""
    _deal_opening_hands(t)
    points, queens, leader = [0, 0], [set(), set()], 0
    solo = t.solo_turns
    while True:
        if solo and len(t.own_turns(0)) >= solo:
            return t.end(0, "The solo turns are done.")
        if not t.zone(0, "hand") and not t.zone(1, "hand"):
            return t.end(_points_leader(points), f"Out of cards: {points[0]} to {points[1]} points.")
        t.next_turn(leader)
        _play_round(t, leader, queens, points, solo)
        if not solo:
            leader = 1 - leader
        _refill_hands(t)

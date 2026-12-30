"""Deckbuilder War battles: what a card may play and counts for, who wins a round, the pot, and whole games."""

import pytest

from card_deck_tester import battle
from card_deck_tester_playing_cards import battle as war
from card_deck_tester_playing_cards import cards
from playing_cards_decks import BALANCED, GAME, deck_cards, run, settled_uids, uid_of


def table(ids0, ids1=()):
    """A table with each seat's cards in its deck, in order."""
    return battle.Table(war.ZONES, [deck_cards(ids0), deck_cards(ids1)], ["A", "B"])


@pytest.mark.parametrize("won, queens, expected", [
    ([], set(), "Needs a Spade card in your Won pile"),
    (["2S"], set(), "Needs the Queen of Spades played first"),
    (["2S"], {"Spades"}, ""),
    (["2H"], {"Spades"}, "Needs a Spade card in your Won pile"),
], ids=["no_spade_won", "spade_won_but_no_queen", "spade_won_and_queen_played", "only_another_suit_won"])
def test_a_king_waits_for_a_won_card_of_its_suit_and_its_queen(won, queens, expected):
    t = table(["KS"] + won)
    king, *rest = t.zone(0, "deck")
    for x in rest:
        t.move(x, "won")
    assert war.why_not(t, king, queens) == expected


@pytest.mark.parametrize("card_id, expected", [("2S", ""), ("QS", "Needs a Spade card in your Won pile"),
                                               ("AS", "Needs a Spade card in your Won pile")])
def test_only_number_cards_play_with_nothing_won(card_id, expected):
    t = table([card_id])
    assert war.why_not(t, t.zone(0, "deck")[0], set()) == expected


def test_a_queen_plays_once_a_card_of_its_suit_is_won():
    t = table(["QS", "2S"])
    queen, two = t.zone(0, "deck")
    t.move(two, "won")
    assert war.why_not(t, queen, set()) == ""


@pytest.mark.parametrize("ids, won_of_suit, expected", [
    (["JH"], 0, 11),
    (["JH", "3H", "4H"], 2, 13),
    (["QH", "3H", "4H"], 2, 12),
], ids=["jack_nothing_won", "jack_two_hearts_won", "queen_gets_no_bonus"])
def test_a_jack_counts_one_more_per_card_of_its_suit_won(ids, won_of_suit, expected):
    t = table(ids)
    card, *won = t.zone(0, "deck")
    for x in won[:won_of_suit]:
        t.move(x, "won")
    assert war.value(t, card) == expected


@pytest.mark.parametrize("a, b, expected", [
    ("2C", "AS", True), ("AS", "2C", False), ("9S", "5H", True), ("5H", "9S", False), ("7H", "7S", False),
], ids=["2_beats_ace", "ace_loses_to_2", "higher_beats_lower", "lower_loses", "equal_values_tie"])
def test_beats_takes_the_higher_value_but_a_2_beats_an_ace(a, b, expected):
    t = table([a], [b])
    assert war.beats(t, t.zone(0, "deck")[0], t.zone(1, "deck")[0]) == expected


@pytest.mark.parametrize("led_id, answer_id, expected", [
    ("9S", "5H", 0), ("5H", "9S", 1), ("7H", "7S", None), ("7H", None, 0),
], ids=["leader_higher", "answer_higher", "tie", "no_answer"])
def test_round_winner_is_the_higher_card_s_seat_or_none_for_a_tie(led_id, answer_id, expected):
    t = table([led_id], [answer_id] if answer_id else [])
    answer = t.zone(1, "deck")[0] if answer_id else None
    assert war.round_winner(t, t.zone(0, "deck")[0], answer, 0) == expected


@pytest.mark.parametrize("hand, led_id, expected", [
    (["3S", "9S", "6S"], None, "6S"),
    (["3S", "9S", "6S"], "5H", "6S"),
    (["3S", "4S"], "9H", "3S"),
], ids=["leading_plays_the_middle", "answering_plays_the_lowest_that_wins", "answering_with_no_winner_plays_lowest"])
def test_the_ai_s_pick(hand, led_id, expected):
    t = table(hand, [led_id] if led_id else [])
    led = t.zone(1, "deck")[0] if led_id else None
    assert war.ai_pick(t, t.zone(0, "deck"), led).card.id == expected


def test_a_tie_waits_in_the_pot_and_the_next_winner_takes_and_scores_it():
    t = table(["7H", "9S"], ["7S", "2C"])
    tie0, win0 = t.zone(0, "deck")
    tie1, lose1 = t.zone(1, "deck")
    war.tie_to_pot(t, [tie0, tie1])
    assert t.zone(0, "pot") == [tie0] and t.zone(1, "pot") == [tie1]
    scored = war.value_of_round(t, [win0, lose1])
    assert scored == 7 + 7 + 9 + 2
    war.settle(t, [win0, lose1], 0, scored, [scored, 0])
    assert t.zone(0, "won") == [win0, tie0] and t.zone(1, "out") == [lose1, tie1]
    assert not t.zone(0, "pot") and not t.zone(1, "pot")


def test_a_player_with_nothing_they_can_lead_puts_their_hand_out():
    t = run(battle.solo(GAME, deck_cards(["KS", "QS", "AS"]), "Deck", 1, stacked=True))
    assert [x.card.id for x in t.zone(0, "out")] == ["KS", "QS", "AS"]
    assert battle.solo_scores(t) == [0]


def test_a_round_the_answering_seat_wins_scores_no_turn():
    t = table(["2S", "3S", "4S"], ["8H", "9H", "10H"])
    t.stacked = True
    war.run_battle(t)
    assert t.reason == "Out of cards: 0 to 36 points." and t.winner == 1
    assert t.own_turns(0) == [1, 3] and not t.scores.get(1) and not t.scores.get(3)
    assert t.scores.get(2) == 10 + 2


def test_ai_battles_play_to_a_finish_and_cards_stay_on_their_owners_side():
    for seed in range(30):
        t = run(battle.play(GAME, [deck_cards(BALANCED), deck_cards(BALANCED)], ["A", "B"], seed))
        assert t.reason.startswith("Out of cards"), t.reason
        for p in (0, 1):
            assert sum(len(t.zone(p, z.key)) for z in war.ZONES) == 20
            assert {x.owner for z in war.ZONES for x in t.zone(p, z.key)} == {p}
        assert t.played_ids[0]


def test_a_person_plays_their_seat_and_an_unplayable_card_is_off():
    decks = [deck_cards(BALANCED), deck_cards(BALANCED)]
    t = run(battle.live(GAME, decks, ["You", "AI"], 3, []))
    assert t.pending and t.pending["p"] == 0 and t.pending["prompt"] == "Choose a card to lead with"
    options = t.pending["options"]
    assert len(options) == 3
    for o in options:
        playable = cards.card(t.pieces[o["uids"][0]].card.id).section == "number"
        assert ("off" not in o) == playable
    first = next(o["id"] for o in options if "off" not in o)
    after = run(battle.live(GAME, decks, ["You", "AI"], 3, [first]))
    assert after.used == 1 and uid_of(first) in settled_uids(after, 0)


def test_a_solo_game_scores_every_turn_since_player_1_never_answers():
    t = run(battle.solo(GAME, deck_cards(BALANCED), "Deck", 5, seed=1))
    scores = battle.solo_scores(t)
    assert len(scores) == 5 and all(s > 0 for s in scores)

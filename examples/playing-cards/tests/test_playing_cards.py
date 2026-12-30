"""Deckbuilder War: the 52 cards, the deck rules the checks read, and battles played to the end."""

import asyncio

from card_deck_tester import battle, checks
from card_deck_tester_playing_cards import PlayingCards, cards
from card_deck_tester_playing_cards import battle as war

GAME = PlayingCards()
NUMBERS = [r + s for s in "SH" for r in ("4", "5", "6", "7", "8", "9", "10")]
BALANCED = NUMBERS + ["QS", "KS", "JH", "QH", "AS", "AH"]   # 20 cards
OWN_ALL = dict.fromkeys(cards.ALL_IDS, 2)


def run(coro):
    return asyncio.run(coro)


def deck_cards(ids):
    return [cards.card(i) for i in ids]


def issues(entries):
    deck = [(cards.card(i), q, run(GAME.card_rules(cards.card(i)))) for i, q in entries]
    return [i["message"] for i in checks.check(deck, GAME.limits, OWN_ALL, resource_label=GAME.resource_label)["issues"]]


def test_the_52_cards_have_their_names_sections_and_suits():
    all_cards = deck_cards(cards.ALL_IDS)
    assert len({c.id for c in all_cards}) == 52
    assert cards.card("QH").name == "Queen of Hearts" and cards.card("QH").section == "face"
    assert cards.card("AS").section == "ace" and cards.card("10D").attrs == {"rank": 10, "suit": "Diamonds", "rank_name": "10"}
    assert cards.card("1H") is None and cards.card("QX") is None


def test_a_balanced_20_card_deck_has_no_problems():
    assert issues([(i, 1) for i in BALANCED]) == []


def test_deck_rules_size_copies_aces_and_a_king_without_its_queen():
    found = issues([("2C", 3), ("AS", 2), ("AH", 2), ("AD", 1), ("KD", 1)])
    assert "Deck has 9 cards; it must have exactly 20." in found
    assert "3 copies of 2 of Clubs; the limit is 2." in found
    assert "5 Aces; the limit is 4." in found
    assert any("King of Diamonds needs Queen of Diamonds" in m for m in found)


def test_a_face_card_with_few_number_cards_of_its_suit_is_warned():
    found = issues([("KC", 1), ("QC", 1), ("2C", 2)])
    assert any("needs a Club card won before it is played" in m for m in found)


def test_a_queen_lists_the_king_it_unlocks():
    assert run(GAME.leads_to_names(cards.card("QS"))) == {"Unlocks": ["King of Spades"]}
    assert run(GAME.leads_to_names(cards.card("KS"))) == {}


def test_search_and_resolve_find_a_card_by_name_or_id():
    assert [c.id for c in run(GAME.search("queen of h"))] == ["QH"]
    assert run(GAME.resolve("King of Clubs", None, None)) == "KC" and run(GAME.resolve("10d", None, None)) == "10D"


def test_ai_battles_play_to_a_finish_and_cards_stay_on_their_owners_side():
    for seed in range(30):
        t = run(battle.play(GAME, [deck_cards(BALANCED), deck_cards(BALANCED)], ["A", "B"], seed))
        assert t.reason.startswith("Out of cards"), t.reason
        for p in (0, 1):
            assert sum(len(t.zone(p, z.key)) for z in war.ZONES) == 20
            assert {x.owner for z in war.ZONES for x in t.zone(p, z.key)} == {p}
        assert t.played_ids[0]


def test_a_face_card_waits_for_a_won_card_of_its_suit():
    t = battle.Table(war.ZONES, [deck_cards(["KS", "QS", "2S"]), []], ["A", "B"])
    king, queen, two = (t.zone(0, "deck")[i] for i in range(3))
    assert war.why_not(t, king, set()) == "Needs a Spade card in your Won pile"
    t.move(two, "won")
    assert war.why_not(t, king, set()) == "Needs the Queen of Spades played first"
    assert war.why_not(t, king, {"Spades"}) == "" and war.why_not(t, queen, set()) == ""


def test_a_jack_counts_one_more_per_card_of_its_suit_won_and_a_2_beats_an_ace():
    t = battle.Table(war.ZONES, [deck_cards(["JH", "3H", "4H"]), deck_cards(["AS", "2C"])], ["A", "B"])
    jack, three, four = t.zone(0, "deck")
    ace, two = t.zone(1, "deck")
    t.move(three, "won")
    t.move(four, "won")
    assert war.value(t, jack) == 13
    assert war.beats(t, two, ace) and not war.beats(t, ace, two)


def test_a_person_plays_their_seat_and_an_unplayable_card_is_off():
    t = run(battle.live(GAME, [deck_cards(BALANCED), deck_cards(BALANCED)], ["You", "AI"], 3, []))
    assert t.pending and t.pending["p"] == 0 and t.pending["prompt"] == "Choose a card to lead with"
    options = t.pending["options"]
    assert len(options) == 3
    for o in options:
        playable = cards.card(t.pieces[o["uids"][0]].card.id).section == "number"
        assert ("off" not in o) == playable
    first = next(o["id"] for o in options if "off" not in o)
    after = run(battle.live(GAME, [deck_cards(BALANCED), deck_cards(BALANCED)], ["You", "AI"], 3, [first]))
    assert after.used == 1 and int(first.split(":")[1]) in [x.uid for x in after.zone(0, "won") + after.zone(0, "out")
                                                            + after.zone(0, "pot")]


def test_a_solo_game_scores_player_0s_turns():
    t = run(battle.solo(GAME, deck_cards(BALANCED), "Deck", 5, seed=1))
    scores = battle.solo_scores(t)
    assert len(scores) == 5 and sum(scores) > 0

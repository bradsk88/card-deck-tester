"""Check-engine tests with a made-up game: creatures grow through stages (Sproutling ->
Thornback -> Bramblequeen), a Grow Potion skips a stage, the Moss Clan rewards an all-clan
deck, and creatures pay costs with Sun or Rain crystals."""

from card_deck_tester.checks import check, leads_to, mark_in_use, unmet_in_collection
from card_deck_tester.model import (AllMust, Card, CardRules, Condition, Cost, Limit, Provides, Requirement,
                                    Route, Section, Selector, Want)

SECTIONS = [Section("creature", "Creatures"), Section("spell", "Spells"), Section("crystal", "Crystals")]
LIMITS = [
    Limit("Deck has {have} cards; it must have exactly 40.", min=40, max=40),
    Limit("{have} copies of {name}; the limit is 3.", Selector.of(not_tags=["basic-crystal"]), per="name", max=3),
    Limit("No starter creature.", Selector.of(tags=["starter"]), min=1),
]


def creature(id, name, grows_from=None, cost=("sun",), tags=()):
    return Card(id, name, "creature", tags={"creature", *tags, *(() if grows_from else ("starter",))}), \
        CardRules(costs=[Cost("Attack", set(cost))])


def grown(card_rules, *routes, ratio=True):
    card, rules = card_rules
    rules.requirements.append(Requirement("grows from", list(routes), ratio=ratio))
    return card, rules


def needs(name):
    return Condition(Selector.of(name=name), name)


def spell(id, name, tags=(), rules=None):
    return Card(id, name, "spell", tags={"spell", *tags}), rules or CardRules()


def crystal(id, kind, only_for=None):
    return Card(id, f"{kind.title()} Crystal", "crystal", tags={"crystal", "basic-crystal"}), \
        CardRules(provides=Provides({kind}, only_for))


SPROUT = creature("s-1", "Sproutling")
THORN = grown(creature("s-2", "Thornback", grows_from=True), Route([needs("Sproutling")]))
QUEEN = grown(creature("s-3", "Bramblequeen", grows_from=True),
              Route([needs("Thornback")]),
              Route([needs("Sproutling"), Condition(Selector.of(tags=["stage-skip"]), "a stage-skip spell")],
                    note="Bramblequeen relies on a stage-skip spell."))
POTION = spell("p-1", "Grow Potion", tags=["stage-skip"])
SUN = crystal("c-1", "sun")


def deck(*pairs, fill=SUN):
    """[(card_rules, qty)] topped up to 40 with `fill`."""
    entries = [(c, q, r) for (c, r), q in pairs]
    n = 40 - sum(q for _, q, _ in entries)
    if n > 0:
        entries.append((fill[0], n, fill[1]))
    return entries


def run(entries, **kw):
    return check(entries, LIMITS, sections=SECTIONS, **kw)


def rules_hit(result, level=None):
    return [i["rule"] for i in result["issues"] if level is None or i["level"] == level]


def test_clean_deck():
    r = run(deck((SPROUT, 3)))
    assert r["ok"], r["issues"]
    assert r["summary"] == {"total": 40, "creature": 3, "crystal": 37}


def test_limits():
    r = run([(POTION[0], 4, POTION[1])])
    msgs = [i["message"] for i in r["issues"] if i["rule"] == "limit"]
    assert "Deck has 4 cards; it must have exactly 40." in msgs
    assert "4 copies of Grow Potion; the limit is 3." in msgs
    assert "No starter creature." in msgs


def test_exempt_from_copy_limit():
    assert "limit" not in rules_hit(run(deck((SPROUT, 3))))   # 37 basic crystals are fine


def test_requirement_unmet():
    r = run(deck((SPROUT, 3), (QUEEN, 2)))
    err = [i for i in r["issues"] if i["rule"] == "requirement"]
    assert len(err) == 1
    assert err[0]["message"] == ("Bramblequeen grows from Thornback, which isn't in the deck. "
                                 "Or: Sproutling + a stage-skip spell (missing a stage-skip spell).")


def test_alternative_route():
    r = run(deck((SPROUT, 3), (QUEEN, 2), (POTION, 2)))
    assert r["ok"], r["issues"]
    assert "alt_route" in rules_hit(r, "info")


def test_ratio():
    r = run(deck((SPROUT, 1), (THORN, 3)))
    assert any(i["rule"] == "ratio" and i["message"] == "3× Thornback but only 1× Sproutling." for i in r["issues"])


def test_suggests_owned_missing_pieces():
    owned = [THORN, POTION]
    r = run(deck((SPROUT, 3), (QUEEN, 2)), owned=[(c, rl) for c, rl in owned], owned_qty={"s-2": 1, "p-1": 2})
    assert {s["card_id"] for s in r["suggestions"]} >= {"s-2", "p-1"}


MOSS = Selector.of(tags=["creature", "clan:moss"])
MOSS_RAT = creature("m-1", "Moss Clan Ratling", tags=["clan:moss"])
ELDER = spell("m-2", "Moss Clan Elder", rules=CardRules(
    wants=[Want(MOSS, "{card} works with Moss Clan creatures, but the deck has none.")],
    all_musts=[AllMust(Selector.of(tags=["creature"]), MOSS, "{card}'s bonus needs every creature to be Moss Clan; also: {others}.")]))
TOTEM = spell("m-3", "Moss Totem", rules=CardRules(
    wants=[Want(MOSS, "{card} needs {min}+ Moss Clan creatures; the deck has {have}.", min=4)]))


def test_wants():
    r = run(deck((SPROUT, 3), (ELDER, 2)))
    assert "want" in rules_hit(r, "warning")

    r = run(deck((MOSS_RAT, 2), (SPROUT, 1), (ELDER, 2), (TOTEM, 1)))
    msgs = [i["message"] for i in r["issues"]]
    assert "Moss Clan Elder's bonus needs every creature to be Moss Clan; also: Sproutling." in msgs
    assert "Moss Totem needs 4+ Moss Clan creatures; the deck has 2." in msgs


def test_synergy_suggestions():
    r = run(deck((MOSS_RAT, 3)), owned=[ELDER, TOTEM], owned_qty={"m-2": 1, "m-3": 1})
    assert {s["card_id"] for s in r["suggestions"]} == {"m-2", "m-3"}   # their wants match the deck


def test_resources():
    rain_only = creature("r-1", "Puddlefin", cost=["rain"])
    r = run(deck((rain_only, 3)))
    assert any(i["rule"] == "resource" and "rain" in i["message"] for i in r["issues"])

    clan_rain = crystal("c-2", "rain", only_for=MOSS)       # restricted provider doesn't count for others
    r = run(deck((rain_only, 3), (clan_rain, 3)))
    assert "resource" in rules_hit(r)
    moss_rain = creature("m-4", "Moss Clan Drip", cost=["rain"], tags=["clan:moss"])
    r = run(deck((moss_rain, 3), (clan_rain, 3)))
    assert "resource" not in rules_hit(r)


def test_ownership():
    r = run(deck((SPROUT, 3)), owned_qty={"s-1": 1})
    own = [i for i in r["issues"] if i["rule"] == "ownership"]
    assert any("3× Sproutling" in i["message"] for i in own)


GLADE = spell("g-1", "Glade Banner", rules=CardRules(
    wants=[Want(Selector.of(tags=["creature"]), "{card} works with creatures, but the deck has none.")]))


def test_suggestions_come_as_whole_lines():
    owned = [SPROUT, THORN, QUEEN]
    r = run(deck((GLADE, 1)), owned=owned, owned_qty={"s-1": 2, "s-2": 1, "s-3": 1})
    assert [(s["card_id"], s["name"]) for s in r["suggestions"]] == [("s-3", "Sproutling → Thornback → Bramblequeen")]
    assert [x["card_id"] for x in r["suggestions"][0]["line"]] == ["s-1", "s-2", "s-3"]


def test_no_suggestion_for_a_line_the_collection_cant_finish():
    r = run(deck((GLADE, 1)), owned=[THORN], owned_qty={"s-2": 3})
    assert r["suggestions"] == []


def test_suggestions_match_the_decks_resources():
    puddlefin = creature("r-1", "Puddlefin", cost=["rain"])
    r = run(deck((GLADE, 1)), owned=[puddlefin, SPROUT], owned_qty={"r-1": 1, "s-1": 1})
    assert [s["card_id"] for s in r["suggestions"]] == ["s-1"]      # the deck has only Sun crystals


def test_needed_pieces_are_suggested_whatever_they_cost():
    rain_sprout = creature("s-9", "Sproutling", cost=["rain"])
    r = run(deck((THORN, 1)), owned=[rain_sprout], owned_qty={"s-9": 1})
    assert [s["card_id"] for s in r["suggestions"]] == ["s-9"]
    assert r["suggestions"][0]["reason"] == "Needed for Thornback"
    assert r["suggestions"][0]["about"] == {"card_id": "s-2", "name": "Thornback"}   # the reason links to it


def test_suggests_whole_lines_the_resources_can_power():
    rain_sprout = creature("w-1", "Dewling", cost=["rain"])
    rain_top = grown(creature("w-2", "Stormtail", grows_from=True, cost=["rain"]), Route([needs("Dewling")]))
    plain = creature("x-1", "Pebblet", cost=())
    plain_top = grown(creature("x-2", "Boulderon", grows_from=True, cost=()), Route([needs("Pebblet")]))
    owned = [SPROUT, THORN, QUEEN, rain_sprout, rain_top, plain, plain_top]
    r = run(deck((POTION, 1)), owned=owned, owned_qty={c.id: 1 for c, _ in owned})
    assert [(s["name"], s["reason"]) for s in r["suggestions"]] == [
        ("Sproutling → Thornback → Bramblequeen", "Full line the deck's sun can pay for"),
        ("Pebblet → Boulderon", "Attack: any resource pays")]       # all-generic lines come last


def test_starters_and_part_paid_cards_rank_below_full_matches():
    gale = creature("g-2", "Galeback", cost=["sun", "rain"])          # the deck has Sun, not Rain
    puddlefin = creature("r-1", "Puddlefin", cost=["rain"])           # nothing in common: not listed
    owned = [gale, SPROUT, THORN, puddlefin, MOSS_RAT]
    r = run(deck((POTION, 1)), owned=owned, owned_qty={c.id: 1 for c, _ in owned})
    assert [(s["name"], s["reason"]) for s in r["suggestions"]] == [
        ("Sproutling → Thornback", "Full line the deck's sun can pay for"),
        ("Moss Clan Ratling", "The deck's sun can pay for it"),         # Sproutling is in the line above
        ("Galeback", "Attack needs rain too")]


def test_cards_using_two_of_the_decks_types_rank_first():
    rain = crystal("c-2", "rain")
    puddlefin = creature("r-1", "Puddlefin", cost=["rain"])
    gale = creature("g-2", "Galeback", cost=["sun", "rain"])
    twin = creature("t-1", "Twinbloom")                               # one Sun attack, one Rain attack
    twin[1].costs.append(Cost("Splash", {"rain"}))
    owned = [MOSS_RAT, puddlefin, gale, twin]
    qty = {c.id: 1 for c, _ in owned}
    r = run(deck((POTION, 1), (rain, 10)), owned=owned, owned_qty=qty)
    assert [s["name"] for s in r["suggestions"]] == ["Galeback", "Twinbloom", "Moss Clan Ratling", "Puddlefin"]
    r = run(deck((POTION, 1)), owned=owned, owned_qty=qty)           # Sun only: no reordering
    assert [s["name"] for s in r["suggestions"]] == ["Moss Clan Ratling", "Twinbloom", "Galeback"]


def test_recommendations_rank_by_value_per_resource_and_unpayable_costs_last():
    def fighter(id, name, *costs):
        return Card(id, name, "creature", tags={"creature", "starter"}), CardRules(costs=[Cost(*c) for c in costs])
    weak = fighter("f-1", "Mossling", ("Tap", {"sun"}, 2, 20))                        # 10 per crystal
    strong = fighter("f-2", "Sunhorn", ("Gore", {"sun"}, 2, 80))                      # 40 per crystal
    split = fighter("f-3", "Dewhorn", ("Gore", {"sun"}, 1, 90), ("Soak", {"rain"}, 1, 10))  # Soak: no Rain
    owned = [weak, split, strong]
    r = run(deck((POTION, 1)), owned=owned, owned_qty={c.id: 1 for c, _ in owned})
    assert [s["name"] for s in r["suggestions"]] == ["Sunhorn", "Mossling", "Dewhorn"]
    assert [s["unpaid"] for s in r["suggestions"]] == [[], [], ["Soak needs rain"]]   # why Dewhorn ranks last


def test_suggests_other_versions_with_new_costs():
    def sprout(id, attack, cost=("sun",)):
        card, _ = creature(id, "Sproutling")
        return card, CardRules(costs=[Cost(attack, set(cost))])
    same = sprout("s-4", "Attack")                    # same move as the deck's copy
    leafy = sprout("s-5", "Leaf Toss")                # a new move the Sun crystals pay for
    soggy = sprout("s-6", "Splash", cost=["rain"])    # a new move nothing in the deck pays for
    owned = [same, leafy, soggy]
    qty = {c.id: 2 for c, _ in owned}
    r = run(deck((SPROUT, 2), (THORN, 2)), owned=owned, owned_qty=qty)
    assert [(s["card_id"], s["reason"]) for s in r["suggestions"]] == [
        ("s-5", "Another version (s-5): Leaf Toss, not on the deck's Sproutling (2 in the deck)"),
        # Thornback needs Sproutling, so the other versions are offered too, whatever their moves cost
        ("s-4", "More Sproutling for Thornback (2 in the deck)"),
        ("s-6", "More Sproutling for Thornback (2 in the deck)")]

    r = run(deck((SPROUT, 3), (THORN, 2)), owned=owned, owned_qty=qty)   # the copy limit (3) is reached
    assert r["suggestions"] == []


def test_unmet_in_collection():
    queen, queen_rules = QUEEN
    owned = lambda *crs: [(c, 1) for c, _ in crs]
    assert unmet_in_collection(queen, queen_rules, owned(SPROUT)) == [
        "Bramblequeen grows from Thornback, which isn't in your collection. "
        "Or: Sproutling + a stage-skip spell (missing a stage-skip spell)."]
    assert unmet_in_collection(queen, queen_rules, owned(THORN)) == []
    assert unmet_in_collection(queen, queen_rules, owned(SPROUT, POTION)) == []   # the other route
    assert unmet_in_collection(*SPROUT, owned()) == []                            # needs nothing


def test_opportunity_want_suggests_without_an_issue():
    card, rules = creature("o-1", "Mossbeak")
    rules.wants.append(Want(Selector.of(name="Grow Potion"), "{card} works with Grow Potion.", level=None))
    r = run(deck(((card, rules), 3), (SPROUT, 3)), owned=[POTION], owned_qty={"p-1": 2})
    assert "want" not in rules_hit(r)
    assert any(s["name"] == "Grow Potion" and s["reason"] == "Helps Mossbeak" for s in r["suggestions"])


def test_met_requirement_still_suggests_other_versions_of_what_it_needs():
    """Two owned Thornbacks; one is in the deck for Bramblequeen. The other is still suggested, even though
    its move costs Rain the deck can't pay, until the deck holds 3 (the copy limit)."""
    thorn_b = grown(creature("s-7", "Thornback", grows_from=True, cost=("rain",)), Route([needs("Sproutling")]))
    owned = [THORN, thorn_b, SPROUT]
    qty = {"s-1": 4, "s-2": 1, "s-7": 1}
    r = run(deck((SPROUT, 2), (THORN, 1), (QUEEN, 1)), owned=owned, owned_qty=qty)
    assert ("s-7", "More Thornback for Bramblequeen (1 in the deck)") in [(s["card_id"], s["reason"]) for s in r["suggestions"]]
    assert "want" not in rules_hit(r) and "requirement" not in rules_hit(r)

    r = run(deck((SPROUT, 2), (THORN, 3), (QUEEN, 1)), owned=owned, owned_qty=qty)
    assert "s-7" not in [s["card_id"] for s in r["suggestions"]]


def test_shared_copies_across_decks():
    from card_deck_tester.checks import shared_copies
    thorn = THORN[0]
    others = {"s-2": [("Moss deck", 2, 7)]}
    [w] = shared_copies([(thorn, 2)], {"s-2": 2}, others)
    assert (w["level"], w["cards"], w["message"]) == ("warning", ["s-2"], "You own 2 Thornback, but your decks use 4:")
    assert w["card_message"] == "You own 2 of this card, but your decks use 4:"     # the card's popup already names it
    assert w["uses"] == [{"qty": 2, "deck": None}, {"qty": 2, "deck": {"id": 7, "name": "Moss deck"}}]   # one line each; other decks link
    assert shared_copies([(thorn, 2)], {"s-2": 4}, others) == []      # enough for both
    assert shared_copies([(thorn, 2)], {"s-2": 2}, {}) == []          # no other deck uses it
    assert shared_copies([(thorn, 3)], {"s-2": 2}, others) == []      # short on its own: the ownership warning says so


def test_shared_with_pairs_decks_and_crowded_cards():
    from card_deck_tester.checks import shared_with
    sprout, thorn, queen = SPROUT[0], THORN[0], QUEEN[0]
    # own 2 Sproutling, 2 Thornback, 1 Bramblequeen. Main uses 2 Thornback + 1 Bramblequeen: clashes with this deck.
    # Sproutling: 1 here, 1 in Main, 1 in Side: any one pair fits, all three don't (crowded, not a clash)
    others = {"s-1": [("Main", 1, 5), ("Side", 1, 6)], "s-2": [("Main", 2, 5)], "s-3": [("Main", 1, 5)]}
    s = shared_with([(sprout, 1), (thorn, 1), (queen, 3)], {"s-1": 2, "s-2": 2, "s-3": 1}, others)
    [main] = s["decks"]
    assert (main["id"], main["name"], main["short"]) == (5, "Main", 2)
    # Bramblequeen: 3 here but only 1 owned, so this deck can have 1 at most; Main holding it costs that 1
    assert [(c["card_id"], c["here"], c["there"], c["owned"], c["short"]) for c in main["cards"]] == [
        ("s-3", 3, 1, 1, 1), ("s-2", 1, 2, 2, 1)]                 # equally short: by name
    [crowded] = s["crowded"]
    assert (crowded["card_id"], crowded["short"], [d["name"] for d in crowded["decks"]]) == ("s-1", 1, ["Main", "Side"])
    assert s["alongside"] == [{"id": 6, "name": "Side"}]          # Main clashes, so it isn't listed as fitting alongside

    assert s["alternates"] == []
    assert shared_with([(thorn, 1)], {"s-2": 3}, others) == {"decks": [], "alternates": [], "crowded": [], "alongside": []}   # enough for both
    # Main as an alternate (out of `others`): its clash is the swap list instead, listed even with nothing to move
    group = [{"id": 5, "name": "Main", "main": True}, {"id": 8, "name": "Spare", "main": False}]
    s = shared_with([(thorn, 1)], {"s-2": 2}, {}, group, {"s-2": [("Main", 2, 5)]})
    assert s["decks"] == [] and [(a["name"], a["main"], a["short"]) for a in s["alternates"]] == [("Main", True, 1), ("Spare", False, 0)]
    # Main uses 5 Thornback of the 2 owned: only the 1 this deck uses has to move; the rest is Main's own shortfall
    [main] = shared_with([(thorn, 1)], {"s-2": 2}, {"s-2": [("Main", 5, 5)]})["decks"]
    assert main["short"] == 1


def test_tallies_count_copies_per_selector():
    from card_deck_tester.checks import tallies
    from card_deck_tester.model import Card, Selector, Tally
    sprout = Card(id="g-1", name="Sprout", section="creature", tags={"creature", "seedling"})
    vine = Card(id="g-2", name="Vine", section="creature", tags={"creature", "grown"})
    rain = Card(id="g-3", name="Rain", section="spell", tags={"spell"})
    t = [Tally("Seedling", Selector.of(tags=["seedling"])), Tally("Grown", Selector.of(tags=["grown"]))]
    assert tallies([(sprout, 3), (vine, 2), (rain, 4)], t) == [{"label": "Seedling", "count": 3}, {"label": "Grown", "count": 2}]
    assert tallies([(rain, 4)], []) == []


def test_leads_to_lists_owned_cards_built_on_it():
    thorn_card, thorn_rules = grown(creature("s-2", "Thornback", grows_from=True), Route([needs("Sproutling")]))
    thorn_rules.requirements[0].leads_to = "Grows into"
    queen_card, queen_rules = QUEEN               # no leads_to label: not listed
    owned = [(thorn_card, thorn_rules, 2), (queen_card, queen_rules, 1)]
    assert leads_to(SPROUT[0], owned) == [{"label": "Grows into", "cards": [{"name": "Thornback", "owned": 2}]}]
    assert leads_to(thorn_card, owned) == []
    thorn_rules.requirements[0].comes_from = "Grows from"
    owned.append((SPROUT[0], SPROUT[1], 3))
    owned.append((creature("s-7", "Sproutling")[0], CardRules(), 2))      # another version: counted under the same name
    assert leads_to(thorn_card, owned, thorn_rules) == [{"label": "Grows from", "cards": [{"name": "Sproutling", "owned": 5}]}]


def test_leads_to_lists_unowned_names_after_owned_ones():
    thorn_card, thorn_rules = grown(creature("s-2", "Thornback", grows_from=True), Route([needs("Sproutling")]))
    thorn_rules.requirements[0].leads_to = "Grows into"
    thorn_rules.requirements[0].comes_from = "Grows from"
    # Nothing owned: the requirement's named card still shows, with none owned
    assert leads_to(thorn_card, [], thorn_rules) == [{"label": "Grows from", "cards": [{"name": "Sproutling", "owned": 0}]}]
    # The game's pool adds the unowned cards it leads to; an owned one keeps its count and comes first
    owned = [(thorn_card, thorn_rules, 2)]
    assert leads_to(SPROUT[0], owned, SPROUT[1], {"Grows into": ["Bramblequeen", "Thornback"]}) == [
        {"label": "Grows into", "cards": [{"name": "Thornback", "owned": 2}, {"name": "Bramblequeen", "owned": 0}]}]
    # The pool naming only the card itself (another version of it): no label with nothing under it
    assert leads_to(SPROUT[0], [], SPROUT[1], {"Grows into": ["Sproutling"]}) == []


def test_in_use_suggestions_rank_below_free_ones_but_above_unpaid_ones():
    row = lambda cid, owned, unpaid=(), needed=False: {"card_id": cid, "owned": owned, "unpaid": list(unpaid), "needed": needed}
    sug = [row("both", 1, ["Bite needs {D}"]), row("off", 2, ["Bite needs {D}"]), row("used", 2), row("free", 3),
           row("part", 3), row("need", 1, needed=True)]
    others = {"both": [("Pears", 1, 7)], "used": [("Pears", 1, 7), ("Plums", 1, 8)], "part": [("Pears", 2, 7)], "need": [("Pears", 1, 7)]}
    mark_in_use(sug, others)
    assert [s["card_id"] for s in sug] == ["need", "free", "part", "used", "off", "both"]
    assert [s["in_use"] for s in sug] == [False, False, False, True, False, True]
    assert sug[3]["other_decks"] == [{"id": 7, "name": "Pears", "qty": 1}, {"id": 8, "name": "Plums", "qty": 1}]

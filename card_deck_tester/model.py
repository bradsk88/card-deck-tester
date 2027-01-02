"""The game-agnostic vocabulary that game plugins translate their cards into.

A plugin maps each of its cards to a `Card` (name, section, tags, attributes) and a
`CardRules` (what the card requires, wants, costs and provides). The core checks decks
using only these types - it never sees game-specific card data."""

from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class Selector:
    """Matches cards. Every given field must match: an exact name, one of `names`, all of `tags`, none of
    `not_tags`, and each attr (a card attr that is a collection matches if it contains the value)."""
    name: str | None = None
    tags: frozenset = frozenset()
    not_tags: frozenset = frozenset()
    attrs: tuple = ()  # ((key, value), ...)
    names: frozenset = frozenset()

    @staticmethod
    def of(name=None, tags=(), not_tags=(), names=(), **attrs):
        return Selector(name, frozenset(tags), frozenset(not_tags), tuple(sorted(attrs.items())), frozenset(names))

    def matches(self, card):
        if self.name is not None and card.name != self.name:
            return False
        if self.names and card.name not in self.names:
            return False
        if not self.tags <= card.tags or self.not_tags & card.tags:
            return False
        for key, want in self.attrs:
            have = card.attrs.get(key)
            if isinstance(have, (set, frozenset, list, tuple)):
                if want not in have:
                    return False
            elif have != want:
                return False
        return True


@dataclass
class Card:
    id: str
    name: str
    section: str                                   # key of one of the game's sections
    image: str | None = None                       # small image URL
    image_large: str | None = None
    subtitle: str = ""                             # e.g. set name and number
    tags: set = field(default_factory=set)
    attrs: dict = field(default_factory=dict)
    details: list = field(default_factory=list)    # [(heading, text)] for the card detail view

    def to_dict(self):
        d = asdict(self)
        d["tags"] = sorted(self.tags)
        d["attrs"] = {k: sorted(v) if isinstance(v, (set, frozenset)) else v for k, v in self.attrs.items()}
        return d


@dataclass
class Condition:
    """At least `min` cards in the deck match `selector`. `label` names them in messages."""
    selector: Selector
    label: str
    min: int = 1


@dataclass
class Route:
    """One way to satisfy a requirement: every condition must hold. `note` is shown (as info)
    when this route is the one the deck relies on, for routes after the first."""
    conditions: list
    note: str | None = None


@dataclass
class Requirement:
    """The card can't be played unless one of `routes` holds. The first route is the normal
    one. `verb` reads as "<card> <verb> <first route>", e.g. "needs". With `ratio`, an info
    note appears when the first route's first condition has fewer copies than this card.
    `leads_to` names the reverse for a card's popup, e.g. "Grows into": a card meeting the first
    route lists the owned cards with this requirement under that label. `comes_from` labels the forward
    direction the same way, e.g. "Grows from": the owned cards that meet this card's first route."""
    verb: str
    routes: list
    ratio: bool = False
    leads_to: str = ""
    comes_from: str = ""


@dataclass
class Want:
    """The card works better with at least `min` deck cards matching `selector`.
    `message` may use {card}, {have} and {min}. With `level=None` it is an opportunity, not a
    problem: owned matching cards are suggested, but the checks list nothing."""
    selector: Selector
    message: str
    min: int = 1
    level: str = "warning"


@dataclass
class AllMust:
    """Every deck card matching `over` should also match `must` (e.g. "all your creatures must
    be X"). `message` may use {card} and {others}."""
    over: Selector
    must: Selector
    message: str
    level: str = "warning"


@dataclass
class Cost:
    label: str                 # what has the cost, e.g. an attack or spell name
    resources: set             # resource keys the cost needs
    amount: int = 0            # how many resources it takes in all (generic ones too), e.g. 3 crystals
    value: float = 0           # what it produces, e.g. apples; recommendations rank by value per resource


@dataclass
class Provides:
    resources: set
    only_for: Selector | None = None   # can only pay for cards matching this


@dataclass
class CardRules:
    requirements: list = field(default_factory=list)
    wants: list = field(default_factory=list)
    all_musts: list = field(default_factory=list)
    costs: list = field(default_factory=list)
    provides: Provides | None = None


@dataclass
class Limit:
    """Deck construction limit. `per="total"` counts all matching cards together; `per="name"`
    applies the limit to each card name separately. `message` may use {have}, {name}, {min}, {max}."""
    message: str
    selector: Selector | None = None   # None = every card
    per: str = "total"
    min: int | None = None
    max: int | None = None


def deck_size(limits):
    """The size a deck must reach: the smallest total a whole-deck limit allows (40 if the game sets none)."""
    sizes = [lim.min for lim in limits if lim.selector is None and lim.per == "total" and lim.min]
    return max(sizes) if sizes else 40


@dataclass
class Tally:
    """A count shown above a deck's checks: copies of deck cards matching `selector` (e.g. "Starter")."""
    label: str
    selector: Selector


@dataclass
class Section:
    key: str
    label: str


@dataclass
class CardSort:
    """A way to order the collection: by a number in each card's `attrs`, cards without one last."""
    attr: str
    label: str
    high_first: bool = True


@dataclass
class CardGroup:
    """A way to group the collection: by a card's `attrs` value (a list puts the card in each of its groups)."""
    attr: str
    label: str
    order: list = field(default_factory=list)    # values shown first, in this order; the rest after, by heading
    names: dict = field(default_factory=dict)    # value -> heading (default: the value)


@dataclass
class OpeningHand:
    """How a game starts. Draw `size` cards; if `needs` is set and no card in the hand matches it,
    shuffle back and redraw. `needs_label` names those cards in messages. `set_aside`:
    [(label, count)] dealt from the rest of the deck after the hand, e.g. ("Compost", 3).
    `turn_draws`: how many more cards to deal after that, one per turn, for `Game.simulate_turns`."""
    size: int = 7
    needs: Selector | None = None
    needs_label: str = ""
    set_aside: list = field(default_factory=list)
    turn_draws: int = 0


@dataclass
class TurnNotes:
    """What a game makes of a test draw's turn draws: one line per draw, plus a note on what it assumed.
    `damage`, if given, is a number per draw (what the turn achieves, e.g. apples picked) that the hand
    dialog charts and Analyze averages; `measure` names it ("apples")."""
    lines: list
    note: str = ""
    damage: list | None = None
    measure: str = ""

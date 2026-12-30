"""The 52 standard playing cards, as card-deck-tester Cards, each with a face drawn as an SVG data URL."""

from urllib.parse import quote

from card_deck_tester.model import Card

SUITS = {"S": ("Spades", "♠", "black"),
         "H": ("Hearts", "♥", "red"),
         "D": ("Diamonds", "♦", "red"),
         "C": ("Clubs", "♣", "black")}
RANKS = {"2": 2, "3": 3, "4": 4, "5": 5, "6": 6, "7": 7, "8": 8, "9": 9, "10": 10, "J": 11, "Q": 12, "K": 13, "A": 14}
_RANK_NAMES = {"J": "Jack", "Q": "Queen", "K": "King", "A": "Ace"}
_INK = {"red": "#c62828", "black": "#1b1b1f"}
_SERIF = 'font-family="Georgia,serif"'


def _rank_name(rank):
    return _RANK_NAMES.get(rank, rank)


def kind(rank):
    """'ace', 'face' or 'number': the card's section."""
    return "ace" if rank == "A" else "face" if rank in "JQK" else "number"


def parse(card_id):
    """'10H' -> ('10', 'H'), or None for an id that isn't a playing card."""
    rank, suit = card_id[:-1], card_id[-1:]
    return (rank, suit) if rank in RANKS and suit in SUITS else None


def _face_middle(rank, symbol, ink):
    """The middle of the face: a framed letter (faces), or a big suit with the rank under it (numbers; an Ace's
    suit is bigger and has no rank)."""
    if kind(rank) == "face":
        return (f'<rect x="20" y="28" width="60" height="84" rx="4" fill="none" stroke="{ink}" stroke-width="1.5"/>'
                f'<text x="50" y="84" font-size="44" font-weight="700" fill="{ink}" text-anchor="middle" '
                f'{_SERIF}>{rank}</text>'
                f'<text x="50" y="104" font-size="16" fill="{ink}" text-anchor="middle">{symbol}</text>')
    if rank == "A":
        return f'<text x="50" y="84" font-size="60" fill="{ink}" text-anchor="middle">{symbol}</text>'
    return (f'<text x="50" y="78" font-size="40" fill="{ink}" text-anchor="middle">{symbol}</text>'
            f'<text x="50" y="104" font-size="18" font-weight="700" fill="{ink}" text-anchor="middle" '
            f'{_SERIF}>{rank}</text>')


def _face_svg(rank, suit):
    """The card's face: corner indices, and its middle (see _face_middle)."""
    _, symbol, colour = SUITS[suit]
    ink = _INK[colour]
    corner = (f'<text x="9" y="22" font-size="17" font-weight="700" fill="{ink}" {_SERIF}>{rank}</text>'
              f'<text x="9" y="39" font-size="15" fill="{ink}">{symbol}</text>')
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 140" width="250" height="350">'
           f'<rect x="1" y="1" width="98" height="138" rx="7" fill="#fdfcf8" stroke="#b9b6ad" stroke-width="1"/>'
           f'{corner}<g transform="rotate(180 50 70)">{corner}</g>{_face_middle(rank, symbol, ink)}</svg>')
    return "data:image/svg+xml;charset=utf-8," + quote(svg)


def card(card_id):
    """The Card for an id like 'QH', or None."""
    parsed = parse(card_id)
    if not parsed:
        return None
    rank, suit = parsed
    suit_name, symbol, colour = SUITS[suit]
    image = _face_svg(rank, suit)
    attrs = {"rank": RANKS[rank], "suit": suit_name, "rank_name": _rank_name(rank)}
    return Card(card_id, f"{_rank_name(rank)} of {suit_name}", kind(rank),
                image=image, image_large=image, subtitle=f"{rank}{symbol}",
                tags={kind(rank), suit_name.lower(), colour}, attrs=attrs)


ALL_IDS = [rank + suit for suit in SUITS for rank in RANKS]

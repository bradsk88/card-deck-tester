# Deck Lab: ideas not built yet

Heavy analyses for later, built on the same trial engine as "Trial in a deck" and "Find the best deck for this"
(`api.trial`, `lines.trial_line`, the staged line search and the 200-game recheck in `static/lab.js`).

## Card Hub push integration (future)

Let Card Hub notify the deck tester when the collection changes. A verified
webhook could trigger a card sync so Labs can trial new arrivals immediately.
Group bursts of changes and keep scheduled sync available for missed events.

## Every card's best deck

For every card in the collection, find the deck it improves most, a swap being required (the card always replaces
something; with a line, as many cards come out as go in). That is "Find the best deck for this" run for each
owned card, collected into one table: card, best deck, swap, rechecked gain, and whether the gain is beyond luck.

Cost: one card in one deck is about 46 swaps at n games plus 2 x 200 rechecks; a line adds up to 20 line swaps.
With 18 decks that is about 850 trial runs per card before the rechecks, so a collection of hundreds of cards is
hours to days. It needs to run in the background (a server-side job with progress, resumable, results stored per
card and deck version) rather than in the browser like the per-card button. Cheaper first passes to consider: skip
cards a deck's checks say it can't use, few games per swap with the recheck only for the top few cards per deck.

## Build the best deck from one kept card

Start from a single card that must stay, and grow a deck around it: add the cards (and lines) that win the most test
battles, one swap at a time, until the deck is full and passes its checks, then improve it by swaps until no swap
gains beyond luck. A hill climb on the trial engine, each step judged on fresh games (the best of many swaps is partly
the luckiest). Variants: keep a set of cards rather than one; draw only from owned cards, or allow a short list of
cards to buy.

Cost: each step tries every candidate card, so the candidate pool (the collection, filtered by the game's checks for
the kept card) sets the price; like the first idea it is a background job with a saved result.

## Selection rounds that can find something

Measured on decks built from the dev collection (a port of Build around's rounds against the API, 2026-12-26): 8
rounds kept no swap on 4 of 4 decks. Two reasons. One card changed moves a deck's win rate by about 1-3 points, and
200 games against 200 have a spread of about 10 wins, so a gain over LAB_BAND (20 wins, 2 spreads) is rare even when
real. And the 10 games per swap that pick the swap to recheck can't tell one deck card from another (a card out for
a basic Energy, 400 games each: every card read between -0.002 and +0.071, a Trainer battles never play +0.028), so
the card taken out is close to random, often a draw Supporter. The candidates are also the build's own leftovers,
ranked below what it already holds.

Ideas: try changes that move more, several cards at once (Energy +-3, support +-3, a whole line in for the deck's
weakest Pokémon), which 800 games can tell apart; take the outs from the build's last fill (its "Another copy" and
"Fits the deck's resources" cards) rather than every deck card; recheck with more games while a swap stays ahead
(a sequential test); or run it as the background job "Build the best deck from one kept card" describes.

## Deck discovery in Labs news

Settings → Labs saves a schedule of 1–24 hours, initially 24. The server checks
on startup and runs overdue work once. Run now starts a fresh comparison.
Each mode samples a random attacker and builds around it from owned copies.
The unshared mode reserves active decks first, including alternate groups.
Incomplete decks and builds with check errors stay out of the feed.

Labs compares total damage over Analyze's turn window in 40 solo games per deck,
using the same seeds. Positive scores reaching 90% of the active median qualify.
In either sharing mode a deck can also qualify by beating the strongest active
deck with at least 75% type overlap. This requires at least one comparable deck.
Overlap sums the smaller share of each type across the two decks. Each Pokémon
copy counts once, split equally across its printed types.
The two batch averages show how much results varied. The feed keeps a snapshot
per game, sharing mode and card list. Saving a draft is optional.

Labs takes an initial inventory snapshot and checks for increases about every
10 seconds while idle. Each newly owned printing or increase in copies queues
one priority trial in both modes. Priority work survives restarts and waits
for a complete active deck. It leaves the regular schedule unchanged.

Enable desktop notifications under Settings → Labs on HTTPS or localhost.
Each browser opts in separately. Web Push works with the app tab closed.
The server needs outbound HTTPS to the browser push service. Use an HTTPS
reverse proxy for LAN access. The app itself can stay private. Set VAPID_SUBJECT
to an operator mailto address or HTTPS origin without a path to override the project URL.
Keep the SQLite database and backups private. They contain the server signing
key and browser subscriptions. If push setup fails, open tabs check every
15 seconds. Reload to retry setup. Settings shows the current delivery mode.

## Discovery standings

Each unique list starts at 1500 Elo. Labs schedules up to 20 different earlier
opponents in the same game. It chooses the closest available rating after
each series and aims 150 points higher on every fifth matchup. Established
decks continue to play when selected by newer discoveries. Both sharing
modes use the same record for identical lists.

Each series uses ten seeds in each seat. Wins plus half the draws divided by
games played gives the score. One Elo update per series uses K = 32 and a
400-point scale. SQLite stores the ratings and results together. Previous
round-robin results count once, in queue order. Unplayed fixtures are
replaced by the remaining placement budget. Failed matchups retry in an hour.

A deck retires after at least 20 opponents if its Elo is below 1400 and
its lifetime score is below 35%. Retired lists can still be reviewed and
saved as drafts under Retired. Retirement leaves active decks untouched.

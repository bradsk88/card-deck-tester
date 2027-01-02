"""Deck Lab: intelligent deck design on top of the core. Trial a card in a deck (bringing its line), find the
best deck for a card. Kept apart like a plugin: its own router, static files and card-dialog chin (see
`main.MODULES`); the core knows only this package's KEY, STATIC, ASSETS and router."""

import os

from .api import router
from . import discovery, push
from .lines import trial_line  # noqa: F401

KEY = "lab"
STATIC = os.path.join(os.path.dirname(__file__), "static")
ASSETS = ["lab.css", "lab.js", "discovery.css", "discovery.js", "alerts.js"]
router.include_router(discovery.router)
router.include_router(push.router)

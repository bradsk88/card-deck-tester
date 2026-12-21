"""Which build is running, for bug reports: each repo's branch and commit, read from its .git (no git program needed),
e.g. "core human-battles@55c496c · ptcg human-battles@ffbd23d". Nothing to bump: every commit is a new version.

The Docker image has no .git: its build runs `python -m card_deck_tester.build /app` (with only HEAD and refs let in by
.dockerignore) and keeps the line in the file VERSION_FILE names; a checkout reads its .git each start.
    python -m card_deck_tester.build <root>   prints the version of <root> and of each folder in <root>/plugins
"""
import os
import sys
from pathlib import Path

PREFIX = "card-deck-tester-"     # a plugin repo's name, shortened: card-deck-tester-ptcg -> ptcg
_version = None


def _git_dir(path):
    """The .git directory of the repo holding `path` (a worktree's .git file points at it), or None."""
    for d in [Path(path).resolve(), *Path(path).resolve().parents]:
        g = d / ".git"
        if g.is_dir():
            return d, g
        if g.is_file():
            text = g.read_text().strip()
            if text.startswith("gitdir:"):
                return d, (d / text[len("gitdir:"):].strip()).resolve()
    return None, None


def head(path):
    """(repo folder name, "branch@sha7") for the repo holding `path`; None outside one."""
    root, g = _git_dir(path)
    if not g or not (g / "HEAD").is_file():
        return None
    common = (g / (g / "commondir").read_text().strip()).resolve() if (g / "commondir").is_file() else g
    ref = (g / "HEAD").read_text().strip()
    if not ref.startswith("ref:"):
        return root.name, ref[:7]                                  # detached
    ref = ref[4:].strip()
    branch = ref.rsplit("refs/heads/", 1)[-1]
    for base in (g, common):
        if (base / ref).is_file():
            return root.name, f"{branch}@{(base / ref).read_text().strip()[:7]}"
    packed = common / "packed-refs"
    if packed.is_file():
        for line in packed.read_text().splitlines():
            sha, _, name = line.partition(" ")
            if name == ref:
                return root.name, f"{branch}@{sha[:7]}"
    return root.name, f"{branch}@?"


def _label(name, core=False):
    return "core" if core else name[len(PREFIX):] if name.startswith(PREFIX) else name


def describe(core_path, plugin_paths):
    parts, seen = [], set()
    for path, core in [(core_path, True), *((p, False) for p in plugin_paths)]:
        g = _git_dir(path)[1]
        h = head(path) if g not in seen else None     # a plugin with no .git of its own isn't the repo around it
        seen.add(g)
        if h:
            parts.append(f"{_label(h[0], core)} {h[1]}")
        elif core:
            parts.append("core ?")
    return " · ".join(parts)


def version():
    """This running build's version line (cached)."""
    global _version
    if _version is None:
        f = os.environ.get("VERSION_FILE")
        if f and Path(f).is_file():
            _version = Path(f).read_text().strip()
        else:
            from . import game
            files = {sys.modules[type(g).__module__].__file__ for g in game.games().values()}
            _version = describe(Path(__file__).parent, sorted(files))
    return _version


if __name__ == "__main__":
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    plugins = sorted(p for p in (root / "plugins").glob("*/") if p.is_dir()) if (root / "plugins").is_dir() else []
    print(describe(root, plugins))

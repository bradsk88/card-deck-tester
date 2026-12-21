"""The build's version line for bug reports: each repo's branch@commit, read from .git without git."""
from card_deck_tester import build


def repo(path, head, refs=None, packed=None):
    g = path / ".git"
    (g / "refs" / "heads").mkdir(parents=True)
    (g / "HEAD").write_text(head + "\n")
    for name, sha in (refs or {}).items():
        (g / "refs" / "heads" / name).write_text(sha + "\n")
    if packed:
        (g / "packed-refs").write_text("# pack-refs with: peeled\n" + "".join(f"{sha} refs/heads/{n}\n" for n, sha in packed.items()))
    return path


def test_core_and_plugins_from_loose_and_packed_refs(tmp_path):
    app = repo(tmp_path / "app", "ref: refs/heads/human-battles", refs={"human-battles": "55c496cb4a3c8e96"})
    repo(app / "plugins" / "card-deck-tester-ptcg", "ref: refs/heads/main", packed={"main": "ffbd23d0123456789"})
    (app / "plugins" / "loose-files").mkdir()     # no .git of its own: left out, not taken for the core repo
    plugins = sorted(p for p in (app / "plugins").iterdir())
    assert build.describe(app, plugins) == "core human-battles@55c496c · ptcg main@ffbd23d"


def test_detached_head_and_a_worktree(tmp_path):
    assert build.head(repo(tmp_path / "d", "ffbd23d0123456789"))[1] == "ffbd23d"
    main = repo(tmp_path / "main", "ref: refs/heads/main", refs={"wt": "abcdef0123"})
    wt_git = main / ".git" / "worktrees" / "wt"
    wt_git.mkdir(parents=True)
    (wt_git / "HEAD").write_text("ref: refs/heads/wt\n")
    (wt_git / "commondir").write_text("../..\n")
    (tmp_path / "wt").mkdir()
    (tmp_path / "wt" / ".git").write_text(f"gitdir: {wt_git}\n")
    assert build.head(tmp_path / "wt") == ("wt", "wt@abcdef0")


def test_the_image_reads_the_line_written_at_build(tmp_path, monkeypatch):
    (tmp_path / "VERSION").write_text("core human-battles@55c496c · ptcg human-battles@ffbd23d\n")
    monkeypatch.setenv("VERSION_FILE", str(tmp_path / "VERSION"))
    monkeypatch.setattr(build, "_version", None)
    from fastapi.testclient import TestClient
    from card_deck_tester import main
    assert TestClient(main.app).get("/api/version").json() == {"version": "core human-battles@55c496c · ptcg human-battles@ffbd23d"}
    monkeypatch.setattr(build, "_version", None)

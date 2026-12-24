from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from skipper_maestro import cli
from skipper_maestro.workspace import _glob_regex, discover, escape_glob


def _flow(path: Path, name: str, tag: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"appId: x\nname: {name}\ntags:\n  - {tag}\n---\n- launchApp\n")


@pytest.fixture
def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    """Run the CLI with the given disabled IDs; record what Maestro received."""
    (tmp_path / ".git").mkdir()
    ws = tmp_path / "flows"
    _flow(ws / "a.yaml", "A", "smoke")
    _flow(ws / "b.yaml", "B", "slow")
    (ws / "config.yaml").write_text("executionOrder:\n  flowsOrder: [B, A]\n")
    monkeypatch.chdir(tmp_path)
    # CI's sync job sets these: the CLI must not reach the real sheet or job summary.
    for name in (
        "SKIPPER_MODE",
        "SKIPPER_CREDENTIALS_FILE",
        "GOOGLE_CREDS_B64",
        "GITHUB_STEP_SUMMARY",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SKIPPER_SPREADSHEET_ID", "id")
    monkeypatch.setenv("SKIPPER_ACCESS_TOKEN", "t")

    def go(disabled: set[str], *extra: str) -> tuple[int, list[str], dict[str, Any]]:
        seen: list[str] = []
        config: dict[str, Any] = {}

        class Resolver:
            def __init__(self, _: object) -> None: ...
            def initialize(self) -> None: ...
            def is_test_enabled(self, i: str) -> bool:
                return i not in disabled

            def get_disabled_until(self, _: str):  # type: ignore[no-untyped-def]
                from datetime import datetime

                return datetime(2099, 1, 1)

            def get_all_entries(self) -> dict[str, None]:
                return {}

        def fake(args: list[str]) -> int:
            seen.extend(args)
            if "--config" in args:
                config.update(yaml.safe_load(Path(args[args.index("--config") + 1]).read_text()))
            return 3

        monkeypatch.setattr(cli, "SkipperResolver", Resolver)
        monkeypatch.setattr(cli, "_maestro", fake)
        return cli.main(["flows", *(["--", *extra] if extra else [])]), seen, config

    return go


def test_disabled_flow_is_excluded_and_removed_from_order(run) -> None:  # type: ignore[no-untyped-def]
    code, _, config = run({"flows/b.yaml > B"})
    assert code == 3
    assert config["flows"] == ["*", "!b.yaml"]
    assert config["executionOrder"]["flowsOrder"] == ["A"]


def test_nothing_disabled_keeps_the_user_config(run) -> None:  # type: ignore[no-untyped-def]
    _, seen, _ = run(set())
    assert seen == ["--config", "flows/config.yaml", "flows"]


def test_all_disabled_does_not_start_maestro(run) -> None:  # type: ignore[no-untyped-def]
    code, seen, _ = run({"flows/a.yaml > A", "flows/b.yaml > B"})
    assert (code, seen) == (0, [])


def test_tags_left_empty_by_skipper_do_not_start_maestro(run) -> None:  # type: ignore[no-untyped-def]
    code, seen, _ = run({"flows/a.yaml > A"}, "--include-tags=smoke")
    assert (code, seen) == (0, [])


def test_discovery_follows_flows_globs(tmp_path: Path) -> None:
    _flow(tmp_path / "top.yaml", "t", "x")
    _flow(tmp_path / "sub" / "deep.yaml", "d", "x")
    assert [f.name for f in discover(tmp_path, {}, None)] == ["t"]
    assert [f.name for f in discover(tmp_path, {"flows": ["**", "!top.yaml"]}, None)] == ["d"]


def test_escaped_path_matches_only_itself() -> None:
    assert _glob_regex(escape_glob("a[1]*.yaml")).fullmatch("a[1]*.yaml")
    assert not _glob_regex(escape_glob("a[1]*.yaml")).fullmatch("a1x.yaml")

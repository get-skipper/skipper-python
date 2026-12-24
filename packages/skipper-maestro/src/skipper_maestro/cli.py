"""``skipper-maestro <flows> [-- <maestro test args>]``.

Maestro has no hook to skip a whole flow, so disabled flows are excluded before launch:
through ``!`` patterns added to a temporary copy of the workspace config.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from skipper_core import (
    Base64Credentials,
    Credentials,
    FileCredentials,
    SheetsWriter,
    SkipperConfig,
    SkipperMode,
    SkipperResolver,
    build_report,
    build_test_id,
    emit_summary,
    mode_from_env,
    normalize_test_id,
)

from .workspace import Flow, discover, escape_glob, read_config, tags_match

_USAGE = "usage: skipper-maestro <flow file or directory> [-- <maestro test arguments>]"


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0].startswith("-") or (len(args) > 1 and args[1] != "--"):
        print(_USAGE, file=sys.stderr)
        return 2
    target, extra = Path(args[0]), args[2:]

    cfg = _config_from_env()
    if cfg is None or not target.exists():
        return _maestro([*extra, str(target)])

    config_arg, extra = _take_option(extra, "--config")
    config_path = Path(config_arg[-1]) if config_arg else None
    if target.is_dir() and config_path is None:
        found = [target / n for n in ("config.yaml", "config.yml") if (target / n).is_file()]
        config_path = found[0] if found else None
    workspace = read_config(config_path)

    resolver = SkipperResolver(cfg)
    resolver.initialize()

    flows = discover(target, workspace, config_path)
    root = _project_root(target.resolve())
    ids = {
        f.path: build_test_id(f.path.resolve().relative_to(root).as_posix(), [f.name])
        for f in flows
    }
    skipped = [f for f in flows if not resolver.is_test_enabled(ids[f.path])]
    enabled = [f for f in flows if f not in skipped]
    for flow in skipped:
        until = resolver.get_disabled_until(ids[flow.path])
        print(f"[skipper] skipping {ids[flow.path]} (disabled until {until:%Y-%m-%d})", flush=True)

    code = _run(target, extra, config_path, workspace, enabled, skipped)
    _finish(cfg, resolver, list(ids.values()), [ids[f.path] for f in skipped])
    return code


def _run(
    target: Path,
    extra: list[str],
    config_path: Path | None,
    workspace: dict[str, Any],
    enabled: list[Flow],
    skipped: list[Flow],
) -> int:
    original = [*extra, *(["--config", str(config_path)] if config_path else []), str(target)]
    if not skipped:
        return _maestro(original)

    # Maestro exits 1 when nothing is left to run: that must not fail a build when it is
    # Skipper that emptied the selection.
    include = _tags(extra, "--include-tags") | set(workspace.get("includeTags") or [])
    exclude = _tags(extra, "--exclude-tags") | set(workspace.get("excludeTags") or [])
    if not any(tags_match(f, include, exclude) for f in enabled) and (
        not enabled or any(tags_match(f, include, exclude) for f in skipped)
    ):
        print("[skipper] every selected flow is disabled, not running Maestro")
        return 0

    filtered = dict(workspace)
    filtered["flows"] = [
        *(workspace.get("flows") or ["*"]),
        *("!" + escape_glob(f.path.relative_to(target).as_posix()) for f in skipped),
    ]
    # Maestro crashes, or silently stops ordering, on a flowsOrder entry it cannot find.
    order = (workspace.get("executionOrder") or {}).get("flowsOrder")
    if order:
        gone = {f.name for f in skipped} - {f.name for f in enabled}
        filtered["executionOrder"] = {
            **workspace["executionOrder"],
            "flowsOrder": [n for n in order if n not in gone],
        }

    with tempfile.TemporaryDirectory(prefix="skipper-maestro-") as tmp:
        generated = Path(tmp) / "config.yaml"
        generated.write_text(yaml.safe_dump(filtered, sort_keys=False), encoding="utf-8")
        return _maestro([*extra, "--config", str(generated), str(target)])


def _finish(
    cfg: SkipperConfig, resolver: SkipperResolver, discovered: list[str], suppressed: list[str]
) -> None:
    entries = resolver.get_all_entries()
    now = datetime.now(tz=timezone.utc)
    ran = {normalize_test_id(i) for i in discovered if i not in suppressed}
    re_enabled = [k for k, v in entries.items() if k in ran and v is not None and v <= now]
    emit_summary(build_report(entries, suppressed, re_enabled))
    if mode_from_env() is SkipperMode.SYNC:
        SheetsWriter(cfg).sync(discovered)


def _maestro(args: list[str]) -> int:
    try:
        return subprocess.run(["maestro", "test", *args], check=False).returncode
    except FileNotFoundError:
        print("[skipper] 'maestro' not found on PATH", file=sys.stderr)
        return 127


def _take_option(args: list[str], name: str) -> tuple[list[str], list[str]]:
    """Split ``--name value`` / ``--name=value`` out of args: (values, remaining args)."""
    values: list[str] = []
    rest: list[str] = []
    it: Iterator[str] = iter(args)
    for arg in it:
        if arg == name:
            values.append(next(it, ""))
        elif arg.startswith(name + "="):
            values.append(arg.split("=", 1)[1])
        else:
            rest.append(arg)
    return values, rest


def _tags(args: list[str], name: str) -> set[str]:
    return {t.strip() for value in _take_option(args, name)[0] for t in value.split(",") if t}


def _project_root(path: Path) -> Path:
    """The enclosing git repository, so IDs do not depend on where the command runs."""
    for parent in (path, *path.parents):
        if (parent / ".git").exists():
            return parent
    return Path.cwd().resolve()


def _config_from_env() -> SkipperConfig | None:
    spreadsheet_id = os.getenv("SKIPPER_SPREADSHEET_ID")
    if not spreadsheet_id:
        return None

    creds_file = os.getenv("SKIPPER_CREDENTIALS_FILE")
    creds_b64 = os.getenv("GOOGLE_CREDS_B64")

    credentials: Credentials
    if creds_file:
        credentials = FileCredentials(path=creds_file)
    elif creds_b64:
        credentials = Base64Credentials(encoded=creds_b64)
    elif os.getenv("SKIPPER_ACCESS_TOKEN"):
        # Keyless auth: the client uses the token and never resolves these credentials.
        credentials = Base64Credentials(encoded="")
    else:
        return None

    return SkipperConfig(
        spreadsheet_id=spreadsheet_id,
        credentials=credentials,
        sheet_name=os.getenv("SKIPPER_SHEET_NAME") or None,
    )

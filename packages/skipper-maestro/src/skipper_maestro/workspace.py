"""Flow discovery, mirroring Maestro's WorkspaceExecutionPlanner."""

from __future__ import annotations

import contextlib
import dataclasses
import re
from pathlib import Path
from typing import Any

import yaml


@dataclasses.dataclass(frozen=True)
class Flow:
    path: Path
    name: str
    tags: frozenset[str]


def read_config(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def read_flow(path: Path) -> Flow:
    header: Any = None
    # An unreadable file stays in the list: Maestro reports the error itself.
    with contextlib.suppress(yaml.YAMLError, UnicodeDecodeError):
        header = next(iter(yaml.safe_load_all(path.read_text(encoding="utf-8"))), None)
    if not isinstance(header, dict):
        header = {}
    return Flow(
        path=path,
        name=str(header.get("name") or path.stem),
        tags=frozenset(header.get("tags") or []),
    )


def discover(target: Path, config: dict[str, Any], config_path: Path | None) -> list[Flow]:
    """Every flow Maestro would consider, before tag filtering."""
    if target.is_file():
        return [read_flow(target)]

    globs = config.get("flows") or ["*"]
    include = [_glob_regex(g) for g in globs if not g.startswith("!")]
    exclude = [_glob_regex(g[1:]) for g in globs if g.startswith("!")]
    ignored = {(target / "config.yaml").resolve(), (target / "config.yml").resolve()}
    if config_path:
        ignored.add(config_path.resolve())

    flows = []
    for path in sorted(target.rglob("*")):
        rel = path.relative_to(target).as_posix()
        if (
            path.suffix in (".yaml", ".yml")
            and path.is_file()
            and path.resolve() not in ignored
            and any(r.fullmatch(rel) for r in include)
            and not any(r.fullmatch(rel) for r in exclude)
        ):
            flows.append(read_flow(path))
    return flows


def tags_match(flow: Flow, include: set[str], exclude: set[str]) -> bool:
    return (not include or bool(flow.tags & include)) and not flow.tags & exclude


def escape_glob(path: str) -> str:
    # Not backslashes: Maestro doubles them before building the matcher.
    return re.sub(r"([*?\[{])", r"[\1]", path)


def _glob_regex(glob: str) -> re.Pattern[str]:
    """Java PathMatcher glob syntax: ``*`` stops at ``/``, ``**`` does not."""
    out: list[str] = []
    in_group = False
    i = 0
    while i < len(glob):
        c = glob[i]
        if c == "\\" and i + 1 < len(glob):
            i += 1
            out.append(re.escape(glob[i]))
        elif glob.startswith("**", i):
            i += 1
            out.append(".*")
        elif c == "*":
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "{":
            in_group = True
            out.append("(?:")
        elif c == "}" and in_group:
            in_group = False
            out.append(")")
        elif c == "," and in_group:
            out.append("|")
        elif c == "[" and "]" in glob[i + 1 :]:
            end = glob.index("]", i + 1)
            body = glob[i + 1 : end].replace("\\", "\\\\").replace("[", "\\[")
            out.append("[" + ("^" + body[1:] if body.startswith("!") else body) + "]")
            i = end
        else:
            out.append(re.escape(c))
        i += 1
    return re.compile("".join(out))

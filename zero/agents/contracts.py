"""Inter-agent communication contracts (Phase 5).

Agents never call each other: the workflow engine hands each agent a
``TaskMessage`` whose ``upstream`` maps the keys of its DIRECT dependencies
to their output dicts. That wiring used to exist only implicitly, scattered
across ``msg.dep(...)`` calls in the specialists. This module pins it as
data, derived from those reads/writes:

- ``provides`` — output keys the agent emits. (Subset-checked: consumers
  only hard-require the keys they truly need.)
- ``requires`` — direct-dependency task keys that must always be wired,
  with the output subkeys the consumer hard-reads.
- ``requires_any_of`` — groups where at least one option must be wired,
  unless the named task param supplies the value (agents check
  ``msg.params`` first, then fall back through upstream).
- ``soft_requires`` — best-effort reads (``msg.dep(...).get(...)`` with
  graceful fallbacks). Documented for tracing; never enforced.

Validation runs at workflow creation for KNOWN agents only. Unknown agent
names (test doubles, future custom agents) are skipped entirely, so the
engine stays usable without a registry entry — declaring a contract is
opt-in. Dependency existence and cycle checks remain the engine's job;
contracts check wiring and output-key compatibility.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


@dataclass(frozen=True)
class AnyOfGroup:
    """At least one option task key must be a direct dependency.

    ``options`` maps task key -> output subkeys the consumer hard-reads.
    The group is also satisfied when ``unless_param`` is set in the task's
    params (the agents' ``msg.params.get(...) or msg.dep(...)`` pattern).
    """

    options: dict[str, frozenset[str]]
    unless_param: str | None = None


@dataclass(frozen=True)
class AgentContract:
    """One agent's side of the inter-agent communication graph."""

    agent: str
    provides: frozenset[str] = frozenset()
    requires: dict[str, frozenset[str]] = field(default_factory=dict)
    requires_any_of: tuple[AnyOfGroup, ...] = ()
    soft_requires: dict[str, frozenset[str]] = field(default_factory=dict)


def _fs(*keys: str) -> frozenset[str]:
    return frozenset(keys)


AGENT_CONTRACTS: dict[str, AgentContract] = {
    "asset": AgentContract(
        agent="asset",
        provides=_fs("imported", "verification", "usage"),
    ),
    "timeline": AgentContract(
        agent="timeline",
        provides=_fs("timeline", "clips", "validation", "duration"),
    ),
    "script": AgentContract(
        agent="script",
        # narration/script/sections/boundaries/captions are added only on the
        # narrated paths; declared so consumers may read them when present.
        provides=_fs("story", "scenes", "provider", "narration", "script",
                     "sections", "boundaries", "captions"),
    ),
    "character": AgentContract(
        agent="character",
        provides=_fs("sprite_dir", "manifest", "frames", "size", "palette",
                     "render_seconds", "quality", "preview", "triangles"),
    ),
    "video": AgentContract(
        agent="video",
        provides=_fs("video", "media", "spec", "voiceover", "background",
                     "overlays", "palette"),
        soft_requires={
            "timeline": _fs("clips"),
            "script": _fs("narration", "scenes", "boundaries"),
            "education": _fs("total_duration", "captions"),
            "music": _fs("path"),
        },
    ),
    "music": AgentContract(
        agent="music",
        provides=_fs("path", "duration", "bpm", "peak_dbfs"),
    ),
    "animation": AgentContract(
        agent="animation",
        provides=_fs("video", "composition", "presence"),
        requires_any_of=(
            AnyOfGroup({"video": _fs("video")}, unless_param="video"),
            AnyOfGroup({"character": _fs("sprite_dir")}, unless_param="sprite_dir"),
        ),
    ),
    "subtitle": AgentContract(
        agent="subtitle",
        provides=_fs("count", "srt", "ass"),
        requires_any_of=(
            AnyOfGroup(
                {"education": _fs("captions"), "script": _fs("scenes")},
                unless_param="captions",
            ),
        ),
    ),
    "thumbnail": AgentContract(
        agent="thumbnail",
        provides=_fs("path", "size"),
        soft_requires={"script": _fs("story")},
    ),
    "education": AgentContract(
        agent="education",
        provides=_fs("scenes", "total_duration", "sources", "captions"),
    ),
    "architecture": AgentContract(
        agent="architecture",
        provides=_fs("triangles", "frames", "preview", "video"),
    ),
    "quality": AgentContract(
        agent="quality",
        provides=_fs("verdict", "score", "failures", "warnings"),
        requires_any_of=(
            AnyOfGroup(
                {
                    "animation": _fs("video"),
                    "architecture": _fs("video"),
                    "video": _fs("video"),
                },
                unless_param="video",
            ),
        ),
    ),
    "publish": AgentContract(
        agent="publish",
        provides=_fs("draft"),
        requires_any_of=(
            AnyOfGroup(
                {"animation": _fs("video"), "video": _fs("video")},
                unless_param="video",
            ),
        ),
        soft_requires={"script": _fs("story")},
    ),
}


def contract_for(agent: str) -> AgentContract | None:
    """Declared contract for an agent name, or None when none is registered."""
    return AGENT_CONTRACTS.get(agent)


def _field(spec: Any, name: str, default: Any = None) -> Any:
    if isinstance(spec, Mapping):
        return spec.get(name, default)
    return getattr(spec, name, default)


def _subkey_problems(
    task_key: str,
    agent: str,
    dep_key: str,
    subkeys: frozenset[str],
    by_key: dict[str, Any],
    contracts: Mapping[str, AgentContract],
) -> list[str]:
    if not subkeys:
        return []
    producer = by_key.get(dep_key)
    if producer is None:
        return []  # unknown dependency: the engine reports it separately
    producer_agent = _field(producer, "agent")
    producer_contract = contracts.get(producer_agent)
    if producer_contract is None:
        return []  # unknown producer agent: output keys cannot be verified
    missing = sorted(set(subkeys) - set(producer_contract.provides))
    if not missing:
        return []
    return [
        f"task {task_key!r} (agent {agent!r}) needs upstream {dep_key!r} "
        f"key(s) {missing} but agent {producer_agent!r} provides "
        f"{sorted(producer_contract.provides)}"
    ]


def validate_specs(
    specs: list[Any],
    contracts: Mapping[str, AgentContract] | None = None,
) -> list[str]:
    """Check task specs against inter-agent contracts; return problems.

    Accepts TaskSpec objects or plain dicts with key/agent/depends_on/params.
    Specs whose agent has no registered contract are skipped (opt-in), as
    are subkey checks against producers with no contract.
    """
    registry: Mapping[str, AgentContract] = (
        AGENT_CONTRACTS if contracts is None else contracts)
    by_key = {_field(s, "key"): s for s in specs}
    problems: list[str] = []
    for spec in specs:
        agent = _field(spec, "agent")
        key = _field(spec, "key")
        contract = registry.get(agent)
        if contract is None:
            continue
        deps = set(_field(spec, "depends_on", ()) or ())
        params = _field(spec, "params", {}) or {}

        for dep_key, subkeys in contract.requires.items():
            if dep_key not in deps:
                problems.append(
                    f"task {key!r} (agent {agent!r}) must depend on "
                    f"{dep_key!r} (required upstream)")
                continue
            problems.extend(_subkey_problems(
                key, agent, dep_key, subkeys, by_key, registry))

        for group in contract.requires_any_of:
            if group.unless_param and params.get(group.unless_param):
                continue
            wired = [dep_key for dep_key in group.options if dep_key in deps]
            if not wired:
                options = " or ".join(sorted(group.options))
                via = (f" or set param {group.unless_param!r}"
                       if group.unless_param else "")
                problems.append(
                    f"task {key!r} (agent {agent!r}) needs one of: "
                    f"{options}{via}")
                continue
            for dep_key in wired:
                problems.extend(_subkey_problems(
                    key, agent, dep_key, group.options[dep_key],
                    by_key, registry))
    return problems

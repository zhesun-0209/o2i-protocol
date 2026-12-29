"""Identity, scope and input validation for O2I."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID, uuid4

VERSION = "0.3"
KINDS = ("agent", "context", "execution")
MODES = ("steer", "interrupt")
SCOPES = frozenset(
    {
        "discover",
        "context.follow",
        "observe.status",
        "observe.events",
        "observe.artifacts",
        "message.send",
        "message.send_unscoped",
        "intervene.steer",
        "intervene.interrupt",
        "respond.input",
        "respond.approval",
    }
)


def timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def identifier(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(
        r"[A-Za-z0-9_-][A-Za-z0-9_.~-]{0,127}", value
    ):
        raise ValueError("Invalid resource identifier")
    return value


def authority_id(value: str) -> str:
    if not isinstance(value, str) or str(UUID(value)) != value:
        raise ValueError("Invalid authority ID")
    return value


def string(value: str, cap: int = 8192) -> str:
    if not isinstance(value, str) or not value or len(value.encode("utf-8")) > cap:
        raise ValueError("Invalid text")
    return value


def uint(value: int, maximum: int = (1 << 53) - 1) -> int:
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError("Invalid unsigned integer")
    return value


def keys(data: dict, required: str, optional: str = "") -> None:
    wanted = set(required.split())
    if not isinstance(data, dict) or not wanted <= data.keys() <= wanted.union(optional.split()):
        raise ValueError("Invalid object shape")


@dataclass(frozen=True, slots=True)
class Ref:
    authority: str
    kind: str
    id: str

    def __post_init__(self):
        authority_id(self.authority)
        identifier(self.id)
        if self.kind not in KINDS:
            raise ValueError("Invalid kind")

    def wire(self) -> dict:
        return {"authority": self.authority, "kind": self.kind, "id": self.id}

    @classmethod
    def parse(cls, data: dict) -> Ref:
        keys(data, "authority kind id")
        return cls(**data)


@dataclass(frozen=True, slots=True)
class Grant:
    """One local authorization decision. Reuse the grant on trustworthy reconnects."""

    scopes: frozenset[str] = frozenset()
    resources: frozenset[Ref] | None = None
    subject: str = field(default_factory=lambda: str(uuid4()))

    def __post_init__(self):
        object.__setattr__(self, "scopes", frozenset(self.scopes))
        if not self.scopes <= SCOPES:
            raise ValueError("Unknown scope")
        if self.resources is not None:
            object.__setattr__(self, "resources", frozenset(self.resources))
            if any(not isinstance(r, Ref) for r in self.resources):
                raise ValueError("Expected exact resource references")
        string(self.subject, 256)

    def allows(self, ref: Ref) -> bool:
        return self.resources is None or ref in self.resources

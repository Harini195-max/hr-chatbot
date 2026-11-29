
from __future__ import annotations

import textwrap
from dataclasses import asdict, dataclass, field


@dataclass
class Card:
    title: str
    fields: list[tuple[str, str]] = field(default_factory=list)
    subtitle: str = ""
    footer: str = ""


@dataclass
class ListBlock:
    title: str
    items: list[str] = field(default_factory=list)


@dataclass
class Response:
    parts: list = field(default_factory=list)              # str | Card | ListBlock
    quick_replies: list[str] = field(default_factory=list)

    @classmethod
    def text(cls, *lines: str, quick_replies=None) -> "Response":
        return cls([line for line in lines if line], list(quick_replies or []))

    def add(self, part) -> "Response":
        self.parts.append(part)
        return self

    def prepend(self, part) -> "Response":
        self.parts.insert(0, part)
        return self

    def extend(self, other: "Response") -> "Response":
        self.parts += other.parts
        self.quick_replies = other.quick_replies or self.quick_replies
        return self

    def plain_text(self) -> str:
        """Flattened text, used for the transcript and in tests."""
        out = []
        for part in self.parts:
            if isinstance(part, Card):
                out.append(" | ".join([part.title, part.subtitle, *(f"{k}: {v}" for k, v in part.fields), part.footer]))
            elif isinstance(part, ListBlock):
                out.append(" | ".join([part.title, *part.items]))
            else:
                out.append(part)
        return "\n".join(filter(None, out))

    def to_dict(self) -> dict:
        def encode(part):
            if isinstance(part, Card):
                return {"type": "card", **asdict(part)}
            if isinstance(part, ListBlock):
                return {"type": "list", **asdict(part)}
            return {"type": "text", "text": part}
        return {"messages": [encode(p) for p in self.parts], "quick_replies": self.quick_replies}

    # ------------------------------------------------------------------ terminal rendering
    def render(self, width: int = 64) -> str:
        lines: list[str] = []
        for part in self.parts:
            if isinstance(part, Card):
                lines += _render_card(part, width)
            elif isinstance(part, ListBlock):
                lines.append(part.title)
                for item in part.items:
                    lines += textwrap.wrap(item, width, initial_indent="  • ", subsequent_indent="    ")
            else:
                lines += textwrap.wrap(part, width) or [""]
        if self.quick_replies:
            lines.append("  ".join(f"[{q}]" for q in self.quick_replies))
        return "\n".join(lines)


def _render_card(card: Card, width: int) -> list[str]:
    inner = width - 4
    title = f" {card.title} "
    lines = ["┌─" + title + "─" * max(0, width - 3 - len(title)) + "┐"]
    body: list[str] = []
    if card.subtitle:
        body += textwrap.wrap(card.subtitle, inner)
    key_width = max((len(k) for k, _ in card.fields), default=0)
    for key, value in card.fields:
        wrapped = textwrap.wrap(str(value), max(10, inner - key_width - 2)) or [""]
        body.append(f"{key.ljust(key_width)}  {wrapped[0]}")
        body += [" " * (key_width + 2) + more for more in wrapped[1:]]
    if card.footer:
        body += textwrap.wrap(card.footer, inner)
    lines += [f"│ {line.ljust(inner)} │" for line in body]
    lines.append("└" + "─" * (width - 2) + "┘")
    return lines

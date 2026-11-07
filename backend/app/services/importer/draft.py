from dataclasses import dataclass, field


@dataclass
class RecipeDraft:
    """A recipe read from somewhere else, not yet reviewed or saved."""

    title: str = ""
    description: str = ""
    servings: int | None = None
    prep_minutes: int | None = None
    cook_minutes: int | None = None
    ingredients: list[str] = field(default_factory=list)  # raw lines, matched later
    # (section heading or None, steps) so "For the crust" style sections survive
    sections: list[tuple[str | None, list[str]]] = field(default_factory=list)
    notes: str = ""
    tags: list[str] = field(default_factory=list)
    source_url: str | None = None
    image_url: str | None = None
    method: str = ""  # "structured" | "headings" | "ai"
    engine: str | None = None  # which AI backend read it, e.g. "llama.cpp on WillPC"
    warnings: list[str] = field(default_factory=list)

    @property
    def step_count(self) -> int:
        return sum(len(steps) for _, steps in self.sections)

    def instructions_markdown(self) -> str:
        out: list[str] = []
        for heading, steps in self.sections:
            if heading:
                out.append(f"**{heading}**")
            out.append("\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1)))
        if self.notes:
            out.append(f"**Notes:** {self.notes}")
        return "\n\n".join(p for p in out if p)

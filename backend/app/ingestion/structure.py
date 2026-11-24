"""Turn a flat block list into sections with a heading path, e.g. ("3 Analysis", "3.2 Cause")."""

from app.ingestion.types import Block, Section


def build_sections(blocks: list[Block], title: str | None) -> list[Section]:
    sections: list[Section] = []
    stack: list[tuple[int, str]] = []
    current = Section(path=(), blocks=[])

    for block in blocks:
        if block.kind == "record":
            # CSV: every row is its own section, labelled by its ID column.
            sections.append(Section(path=(block.fields.get("_label", "Row"),), blocks=[block]))
            continue
        if block.kind == "heading":
            # The document title is used in every chunk header already. Don't repeat it.
            if title and block.text == title and not stack and not current.blocks:
                continue
            if current.blocks:
                sections.append(current)
            while stack and stack[-1][0] >= block.level:
                stack.pop()
            stack.append((block.level, block.text))
            current = Section(path=tuple(text for _, text in stack), blocks=[])
            continue
        current.blocks.append(block)

    if current.blocks:
        sections.append(current)
    return sections

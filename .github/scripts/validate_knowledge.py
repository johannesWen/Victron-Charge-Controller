"""Check the repository's inline Markdown knowledge links and document structure."""

from pathlib import Path
import re
import sys
from urllib.parse import unquote, urlsplit

INDEX = Path("knowledge/README.md")
ENTRY = Path("AGENTS.md")
ADR_DIR = Path("knowledge/decisions")
ADR_SECTIONS = ("Status", "Context", "Decision", "Consequences", "Verification")
LINK = re.compile(r'\[[^\]\n]*\]\(\s*(<[^>]+>|(?:[^\s()]|\([^()]*\))*)(?:\s+"[^"]*")?\s*\)')


def prose(path: Path) -> str:
    """Ignore fenced examples but preserve line numbers for diagnostics."""
    lines = []
    fence = ""
    for line in path.read_text(encoding="utf-8").splitlines():
        if fence:
            marker = line.strip()
            if marker.startswith(fence) and not marker.strip(fence[0]):
                fence = ""
        elif match := re.match(r"^\s*(`{3,}|~{3,})", line):
            fence = match[1]
        else:
            lines.append(line)
            continue
        lines.append("")
    return "\n".join(lines)


def anchors(text: str) -> set[str]:
    result = set()
    for title in re.findall(r"^#{1,6}\s+(.+)$", text, re.MULTILINE):
        base = re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-")
        slug = base
        suffix = 0
        while slug in result:
            suffix += 1
            slug = f"{base}-{suffix}"
        result.add(slug)
    return result


def structure(path: Path, text: str, numbers: dict[str, Path]) -> list[str]:
    errors = []
    if not re.match(r"# [^\s]", text):
        errors.append(f"{path}: expected a level-one title")
    if path.name == "README.md" or path in (ENTRY, Path("knowledge/glossary.md")):
        return errors
    if path.parent == Path("knowledge/maintenance/templates"):
        return errors
    sections = {}
    for part in re.split(r"^## ", text, flags=re.MULTILINE)[1:]:
        name, _, content = part.partition("\n")
        sections[name.strip()] = content.strip()
    required = ("Verification",)
    if path.parent == ADR_DIR:
        required = ADR_SECTIONS
        if match := re.fullmatch(r"(\d{4})-[a-z0-9]+(?:-[a-z0-9]+)*\.md", path.name):
            previous = numbers.setdefault(match[1], path)
            if previous != path:
                errors.append(f"{path}: duplicate ADR number with {previous}")
        else:
            errors.append(f"{path}: expected NNNN-decision-name.md")
        if sections.get("Status") not in {"Accepted", "Superseded"}:
            errors.append(f"{path}: invalid ADR status (use Accepted or Superseded)")
    for name in required:
        if not sections.get(name):
            errors.append(f"{path}: missing or empty ## {name}")
    return errors


def validate(root: Path) -> list[str]:
    root = root.resolve()
    pages = {p.relative_to(root) for p in (root / "knowledge").rglob("*.md")}
    errors = []
    graph = {}
    numbers = {}
    for page in sorted(pages | {ENTRY, INDEX}):
        graph[page] = set()
        if not (root / page).is_file():
            errors.append(f"{page}: missing entry point")
            continue
        text = prose(root / page)
        errors.extend(structure(page, text, numbers))
        for number, line in enumerate(text.splitlines(), 1):
            line = re.sub(r"`[^`]*`", "", line)
            where = f"{page}:{number}"
            if re.match(r"^\s*\[[^\]]+\]:", line) or re.search(r"\]\[[^\]]*\]", line):
                errors.append(f"{where}: use inline Markdown links instead of references")
            for match in LINK.finditer(line):
                url = match[1].strip("<>")
                try:
                    parts = urlsplit(url)
                except ValueError:
                    errors.append(f"{where}: invalid link {url!r}")
                    continue
                if parts.scheme in {"http", "https", "mailto"}:
                    continue
                target = root / page
                if parts.path:
                    target = (target.parent / unquote(parts.path)).resolve()
                if (not url or parts.scheme or parts.netloc or parts.path.startswith("/")
                        or not target.is_relative_to(root) or not target.exists()):
                    errors.append(f"{where}: broken local link {url!r}")
                    continue
                if parts.fragment and target.suffix == ".md" and target.is_file():
                    if unquote(parts.fragment) not in anchors(prose(target)):
                        errors.append(f"{where}: missing heading {url}")
                relative = target.relative_to(root)
                if relative in pages:
                    graph[page].add(relative)

    if INDEX not in graph[ENTRY]:
        errors.append(f"{ENTRY}: link directly to {INDEX}")
    reached = set()
    pending = [INDEX]
    while pending:
        page = pending.pop()
        if page not in reached:
            reached.add(page)
            pending.extend(graph[page] - reached)
    errors.extend(f"{p}: unreachable from {INDEX}" for p in sorted(pages - reached))
    return errors


if __name__ == "__main__":
    problems = validate(Path(__file__).resolve().parents[2])
    if problems:
        print("\n".join(problems), file=sys.stderr)
        sys.exit(1)
    print("Knowledge validation passed.")

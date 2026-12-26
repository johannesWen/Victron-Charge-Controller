"""Run with python -m unittest discover -s .github/scripts."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from validate_knowledge import validate


class KnowledgeTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.put("AGENTS.md", "# Start\n[Map](knowledge/README.md)")
        self.index("[Topics](domain/first.md)")
        self.topic("first", "[Next](second.md#verification)")
        self.topic("second", "[Back](first.md)")

    def put(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def index(self, body):
        self.put("knowledge/README.md", f"# Map\n{body}")

    def topic(self, name, body):
        self.put(f"knowledge/domain/{name}.md", f"# Topic\n{body}\n## Verification\nSee test.")

    def errors(self):
        return "\n".join(validate(self.root))

    def test_links_and_fenced_examples(self):
        self.put("file name.py", "")
        self.topic("second", """[Code](../../file%20name.py)
[Site](https://example.com) [Local](#verification) [File](<../../file name.py>)
`[example](missing)`
```markdown
[missing](path)
```
~~~mermaid
[example](path)
~~~""")
        self.assertEqual(validate(self.root), [])

    def test_moved_source_or_heading(self):
        self.topic("second", "[code](../../old.py) [section](first.md#old)")
        errors = self.errors()
        self.assertIn("second.md:2: broken local link '../../old.py'", errors)
        self.assertIn("missing heading first.md#old", errors)

    def test_reference_links_cannot_hide_missing_targets(self):
        self.topic("second", "[Code][file]\n[file]: ../../old.py")
        self.assertIn("use inline Markdown links", self.errors())

    def test_malformed_url_is_reported_with_location(self):
        self.topic("second", "[invalid](https://[bad-url)")
        self.assertIn("second.md:2: invalid link", self.errors())

    def test_entry_must_reach_index_directly(self):
        self.put("AGENTS.md", "# Start\n[Topic](knowledge/domain/first.md)")
        self.assertIn("link directly", self.errors())

    def test_missing_index(self):
        (self.root / "knowledge/README.md").unlink()
        self.assertIn("missing entry point", self.errors())

    def test_cycle_without_route_from_index(self):
        self.index("[Start](../AGENTS.md)")
        errors = self.errors()
        for name in ("first", "second"):
            self.assertIn(f"{name}.md: unreachable", errors)

    def test_empty_section_or_missing_title(self):
        self.put("knowledge/domain/first.md", "Topic\n## Verification\n\n## Notes\nText")
        errors = self.errors()
        self.assertIn("expected a level-one title", errors)
        self.assertIn("missing or empty ## Verification", errors)

    def test_outside_repository(self):
        self.topic("second", "[outside](../../../)")
        self.assertIn("broken local link", self.errors())

    def test_decision_records(self):
        record = """# Reader
## Status
Accepted
## Context
Repeats.
## Decision
Observe.
## Consequences
Extra connection.
## Verification
Test.
"""
        self.index("[Reader](decisions/0001-reader.md) [Topics](domain/first.md)")
        self.put("knowledge/decisions/0001-reader.md", record)
        self.assertEqual(validate(self.root), [])
        self.put("knowledge/decisions/0001-other.md", record.replace("Accepted", "Pending"))
        self.put("knowledge/decisions/wrong.md", "# Choice")
        errors = self.errors()
        for problem in ("duplicate ADR", "invalid ADR status", "NNNN-", "missing or empty ## Context"):
            self.assertIn(problem, errors)

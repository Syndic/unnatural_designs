"""Tests for versions.py."""

import tempfile
import unittest
from pathlib import Path

from meta.scripts.releases import versions
from meta.scripts.releases.versions import Version


class TestParse(unittest.TestCase):
    def test_both_shapes_parse(self):
        self.assertEqual(versions.parse("1.2.3"), Version(1, 2, 3, snapshot=False))
        self.assertEqual(versions.parse("0.0.0+snapshot"), Version(0, 0, 0, snapshot=True))

    def test_a_version_prints_as_it_was_written(self):
        for text in ("10.20.30", "0.0.0+snapshot"):
            with self.subTest(text=text):
                self.assertEqual(str(versions.parse(text)), text)

    def test_everything_else_is_refused(self):
        for text in (
            "",
            "1.2",
            "1.2.3.4",
            "v1.2.3",
            "01.2.3",
            "1.2.3-rc1",
            "1.2.3+SNAPSHOT",
            "1.2.3+build5",
            "1.2.3 ",
            "1.2.3\n",
            "1.2.3+snapshot+snapshot",
        ):
            with self.subTest(text=text):
                self.assertIsNone(versions.parse(text))


class TestRead(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def write(self, name: str, content: str) -> Path:
        path = self.root / name
        path.write_text(content, encoding="utf-8")
        return path

    def test_a_version_file_is_the_version_and_a_newline(self):
        self.assertEqual(
            versions.read(self.write("VERSION", "1.2.3+snapshot\n")), Version(1, 2, 3, True)
        )

    def test_a_pyproject_carries_it_as_a_field(self):
        path = self.write("pyproject.toml", '[project]\nname = "x"\nversion = "2.0.1"\n')
        self.assertEqual(versions.read(path), Version(2, 0, 1, False))

    def test_a_missing_file_is_a_reason_not_a_version(self):
        self.assertIsInstance(versions.read(self.root / "VERSION"), str)

    def test_an_unparseable_file_is_a_reason_that_quotes_it(self):
        reason = versions.read(self.write("VERSION", "one point oh\n"))
        self.assertIsInstance(reason, str)
        self.assertIn("one point oh", reason)

    def test_surrounding_whitespace_is_not_trimmed_away(self):
        self.assertIsInstance(versions.read(self.write("VERSION", " 1.2.3\n\n")), str)

    def test_a_pyproject_without_the_field_is_a_reason(self):
        for content in (
            '[project]\nname = "x"\n',
            "[tool.x]\n",
            "not toml [",
            "[project]\nversion = 3\n",
        ):
            with self.subTest(content=content):
                self.assertIsInstance(versions.read(self.write("pyproject.toml", content)), str)


if __name__ == "__main__":
    unittest.main()

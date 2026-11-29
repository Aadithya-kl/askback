"""A report is uploaded and shared, so our messages are built without this machine's paths.

Every report writer is held to the same assertion as the SARIF one, on real runs whose
files lie outside the repository, under a directory named after a person.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from test_sarif import LOOKS_ABSOLUTE, strings

from askback import AppConfig, ChatResponse, evaluate, gate
from askback.cli import main
from askback.core.paths import describe_error, display_path
from askback.reporting import write_reports

ROOT = Path(__file__).resolve().parents[1]
WHO = "Jane Private"
FORMATS = ("json", "junit", "sarif", "md", "html")


def texts(path: Path) -> list[str]:
    """Every string a reader of the file would be shown."""
    body = path.read_text(encoding="utf-8")
    if path.name.endswith(".xml"):
        nodes = list(ET.fromstring(body).iter())
        return [v for n in nodes for v in (*n.attrib.values(), n.text or "")]
    if path.suffix in {".json", ".sarif"}:
        document = json.loads(body)
        document.pop("$schema", None)
        return list(strings(document))
    return [body]


def assert_no_path(written: dict[str, Path]) -> None:
    for fmt, path in written.items():
        found = texts(path)
        assert not [t for t in found if WHO in t], fmt
        # HTML and markdown are markup, where the pattern would only find closing tags.
        if fmt in {"json", "junit", "sarif"}:
            assert [t for t in found if LOOKS_ABSOLUTE.search(t)] == [], fmt


class TestTheHelpers:
    def test_a_path_in_the_repository_is_relative_to_it(self) -> None:
        assert display_path(ROOT / "examples" / "hr" / "config.yaml") == "examples/hr/config.yaml"

    def test_a_path_outside_it_is_its_name(self, tmp_path: Path) -> None:
        assert display_path(tmp_path / WHO / "baseline.json") == "baseline.json"

    def test_the_home_directory_itself_is_not_named(self) -> None:
        assert Path.home().name not in display_path(Path.home())

    def test_an_os_error_names_its_file_without_the_directories(self, tmp_path: Path) -> None:
        with pytest.raises(OSError) as caught:
            (tmp_path / WHO / "token.txt").read_text(encoding="utf-8")

        said = describe_error(caught.value)

        assert said.startswith("FileNotFoundError: ") and said.endswith("token.txt")
        assert WHO not in said and not LOOKS_ABSOLUTE.search(said)

    def test_another_error_is_said_as_it_is(self) -> None:
        assert describe_error(ValueError("bad value")) == "ValueError: bad value"


@pytest.mark.parametrize("baseline", ["absent", "corrupt", "a-directory"])
def test_a_baseline_that_cannot_be_read_puts_no_path_in_any_report(
    tmp_path: Path, baseline: str
) -> None:
    home = tmp_path / WHO
    home.mkdir()
    path = home / "baseline.json"
    if baseline == "corrupt":
        path.write_text("{", encoding="utf-8")
    if baseline == "a-directory":
        path.mkdir()
    suite = home / "mine.yaml"
    suite.write_text(
        "schema_version: 2\ncases:\n  - id: a\n    turns: [{user: hi}]\n", encoding="utf-8"
    )

    code = main([
        "eval", "--quiet", "--format", ",".join(FORMATS), "--dataset", str(suite),
        "--reports-dir", str(tmp_path / "out"), "--name", "r",
        "--compare-baseline", "--baseline", str(path),
    ])
    written = {p.name: p for p in (tmp_path / "out").iterdir()}

    assert code == 3 and len(written) == len(FORMATS)
    assert "baseline.json" in written["r.junit.xml"].read_text(encoding="utf-8")
    assert_no_path({
        "json": written["r.json"], "junit": written["r.junit.xml"], "sarif": written["r.sarif"],
        "md": written["r.md"], "html": written["r.html"],
    })


class _ReadsAMissingFile:
    """An adapter whose credential file is not there: the error names it."""

    keeps_conversation = True

    def __init__(self, path: Path) -> None:
        self.path = path

    def send(self, request: object, **_: object) -> ChatResponse:
        self.path.read_text(encoding="utf-8")
        raise AssertionError("unreachable")

    def describe(self) -> dict[str, str]:
        return {"adapter": "test"}

    def close(self) -> None:
        return None

    def __enter__(self) -> _ReadsAMissingFile:
        return self

    def __exit__(self, *_: object) -> None:
        return None


def test_a_case_that_errored_on_a_file_puts_no_path_in_any_report(tmp_path: Path) -> None:
    config = AppConfig.load(None)
    report = evaluate(config, adapter=_ReadsAMissingFile(tmp_path / WHO / "token.txt"))
    decision = gate(report, config)

    written = write_reports(
        report, tmp_path / "out", formats=FORMATS, gates=decision.verdicts, redaction="full"
    )

    assert report.cases[0].error and "token.txt" in report.cases[0].error
    assert_no_path(written)

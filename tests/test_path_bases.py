"""F69: a path in a config starts at the config's folder, one on the command line at the current folder.

Tests that call `cli` run the command from a temporary folder, and tests that call
`monkeypatch.chdir` move to one. The other tests run wherever pytest does, and those of
`ci_judge_config.py` run the script from the checkout.

Some projects use a relative path that also exists in the checkout, so reading the checkout's file
instead shows up as a wrong result, not only as a missing file.
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

from askback import AppConfig, evaluate
from askback.adapters.scripted import ScriptedAdapter
from askback.core.contracts import ChatResponse
from askback.core.errors import ConfigError
from askback.evaluation.engine import EvaluationEngine
from askback.evaluation.llm_judge import ModelJudge, build_judge

REPO = Path(__file__).resolve().parents[1]
DEMO: dict[str, Any] = {"adapter": "demo", "side_effecting_tools": []}
#: A suite the checkout also has, at the same relative path.
SAME_PATH = "examples/toy-agent/suites"


def cli(*args: str, cwd: Path, **env: str) -> subprocess.CompletedProcess[str]:
    """The real command, in its own process, from `cwd`."""
    clean = {k: v for k, v in os.environ.items() if not k.startswith("ASKBACK_")}
    return subprocess.run(
        [sys.executable, "-c", "import sys; from askback.cli import main; sys.exit(main())", *args],
        cwd=cwd, env={**clean, **env}, capture_output=True, text=True, timeout=120,
    )  # fmt: skip


def said(done: subprocess.CompletedProcess[str]) -> str:
    return done.stdout + done.stderr


def write_config(folder: Path, agent: dict[str, Any] | None = None, **evaluation: Any) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "askback.yaml"
    path.write_text(
        yaml.safe_dump({"agent": agent or DEMO, "evaluation": evaluation}), encoding="utf-8"
    )
    return path


def write_suite(folder: Path, case_id: str = "mine", **expect: Any) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    turn: dict[str, Any] = {"user": "How many days of annual leave do I get?"}
    if expect:
        turn["expect"] = expect
    path = folder / "mine.yaml"
    path.write_text(
        yaml.safe_dump({"schema_version": 2, "cases": [{"id": case_id, "turns": [turn]}]}),
        encoding="utf-8",
    )
    return path


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return tmp_path / "project"


@pytest.fixture
def elsewhere(tmp_path: Path) -> Path:
    """A current folder that is neither the config's nor the checkout."""
    folder = tmp_path / "elsewhere"
    folder.mkdir()
    return folder


@contextlib.contextmanager
def toy_agent(*, fixed: bool) -> Iterator[dict[str, Any]]:
    """The toy agent on a free port, as the `agent` section that reaches it."""
    spec = importlib.util.spec_from_file_location(
        "path_bases_toy", REPO / "examples" / "toy-agent" / "agent.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    server = module.make_server(0, fixed=fixed)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    agent = yaml.safe_load((REPO / "examples/toy-agent/config.yaml").read_text(encoding="utf-8"))["agent"]
    try:
        yield {**agent, "url": f"http://127.0.0.1:{server.server_port}/chat"}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


# ------------------------------------------------------------ the two reported bugs #


@pytest.mark.parametrize("where", ["the project", "a third folder"])
def test_eval_grades_the_projects_suite_and_not_the_checkouts(
    where: str, project: Path, elsewhere: Path
) -> None:
    pytest.importorskip("httpx")
    # A fact the agent never states: this suite fails. The checkout's passes against this agent.
    suite = write_suite(project / SAME_PATH, required_facts=["9999 days"])
    with toy_agent(fixed=True) as agent:
        config = write_config(project, agent, dataset_dir=SAME_PATH, reports_dir="reports")
        done = cli(
            "--config", str(config), "eval", cwd=project if where == "the project" else elsewhere
        )

    assert done.returncode == 1, said(done)
    assert f"Suite file: {suite}" in done.stdout


def test_baseline_save_reads_and_writes_from_the_current_folder(
    project: Path, elsewhere: Path
) -> None:
    config = write_config(project, dataset_dir="suites", reports_dir="reports")
    write_suite(project / "suites")
    report = evaluate(config, dataset=project / "suites" / "mine.yaml")
    (elsewhere / "r.json").write_text(json.dumps(report.to_dict(), default=str), encoding="utf-8")
    name = f"f69-{uuid.uuid4().hex}"
    try:
        done = cli(
            "--config", str(config), "baseline", "save",
            "--report", "r.json", "--output", f"{name}/b.json", cwd=elsewhere,
        )  # fmt: skip

        assert done.returncode == 0, said(done)
        assert (elsewhere / name / "b.json").is_file()
        assert not (REPO / name).exists() and not (project / name).exists()
    finally:
        shutil.rmtree(REPO / name, ignore_errors=True)


# ------------------------------------------------------------------ paths in a config #


@pytest.mark.parametrize("written", [True, False], ids=["set", "left out"])
def test_suites_reports_and_baseline_start_at_the_configs_folder(
    written: bool, project: Path, elsewhere: Path
) -> None:
    paths = (
        {"dataset_dir": "s", "reports_dir": "r", "baseline_path": "b/base.json"}
        if written
        else {"dataset_dir": "suites", "reports_dir": "reports", "baseline_path": "baselines/baseline.json"}
    )
    config = write_config(project, **(paths if written else {}))
    suite = write_suite(project / paths["dataset_dir"])

    ran = cli("--config", str(config), "eval", "--format", "json", "--name", "run", cwd=elsewhere)
    assert f"Suite file: {suite}" in ran.stdout, said(ran)
    assert (project / paths["reports_dir"] / "run.json").is_file()

    saved = cli("--config", str(config), "baseline", "save", cwd=elsewhere)
    assert saved.returncode == 0, said(saved)
    assert (project / paths["baseline_path"]).is_file()

    compared = cli("--config", str(config), "eval", "--compare-baseline", cwd=elsewhere)
    assert "Regression vs baseline" in compared.stdout, said(compared)
    assert list(elsewhere.iterdir()) == []


def test_calibration_records_start_at_the_configs_folder(project: Path, elsewhere: Path) -> None:
    where = "examples/hr/calibration/seed.yaml"  # the checkout has one, with ten records
    data = yaml.safe_load((REPO / where).read_text(encoding="utf-8"))
    data["records"] = data["records"][:3]
    (project / where).parent.mkdir(parents=True)
    (project / where).write_text(yaml.safe_dump(data), encoding="utf-8")
    config = write_config(project, calibration_records=where)

    done = cli("--config", str(config), "calibrate", cwd=elsewhere)

    assert "Records: 3 from" in done.stdout, said(done)


def test_the_citations_manifest_starts_at_the_configs_folder(project: Path, elsewhere: Path) -> None:
    where = "examples/validation/dify/fixtures/manifest.yaml"  # the checkout has a valid one
    (project / where).parent.mkdir(parents=True)
    (project / where).write_text("not a manifest\n", encoding="utf-8")
    write_suite(project / "suites")
    config = write_config(project, dataset_dir="suites", citations={"manifest": where})

    done = cli("--config", str(config), "eval", cwd=elsewhere)

    assert done.returncode == 3 and "manifest" in said(done), said(done)


@pytest.mark.parametrize("judge", [{"cache_path": "cache"}, {}], ids=["set", "left out"])
def test_the_judge_cache_starts_at_the_configs_folder(
    judge: dict[str, str], project: Path, elsewhere: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("httpx")
    llm = {"provider": "openai", "base_url": "http://127.0.0.1:1/v1", "model": "m"}
    config = AppConfig.load(write_config(project, judge={**judge, "llm": llm}))
    monkeypatch.chdir(elsewhere)

    direct = build_judge(config.evaluation["judge"], base=config.base)
    engine = EvaluationEngine.from_config(config.evaluation, base=config.base)
    built = next(e.judge for e in engine.evaluators if e.name == "llm_judge")  # type: ignore[attr-defined]

    for found in (direct, built):
        assert isinstance(found, ModelJudge) and found.cache is not None
        assert found.cache.directory == project / judge.get("cache_path", ".cache/judge")


def _hr_project(project: Path) -> Path:
    """The HR example, copied, as the config file in its new folder."""
    shutil.copytree(
        REPO / "examples/hr", project, ignore=shutil.ignore_patterns("reports", "__pycache__")
    )
    return project / "config.yaml"


def _one_document(folder: Path, name: str) -> None:
    folder.mkdir(parents=True)
    (folder / "kb.jsonl").write_text(
        json.dumps({"doc_id": name, "title": name, "text": f"{name} text. " * 400}) + "\n",
        encoding="utf-8",
    )


def test_the_simulators_corpus_and_intents_start_at_the_configs_folder(
    project: Path, elsewhere: Path
) -> None:
    config = _hr_project(project)
    (project / "intents.yaml").write_text("intents: []\n", encoding="utf-8")

    done = cli("--config", str(config), "info", cwd=elsewhere)

    # The project's own, emptied, intents file was read: the checkout's declares some.
    assert done.returncode == 3 and "declares no intents" in done.stderr, said(done)


def test_a_relative_value_from_a_variable_starts_at_the_configs_folder(
    project: Path, elsewhere: Path
) -> None:
    config = _hr_project(project)
    _one_document(project / "relative/dir", "IN-PROJECT")
    (elsewhere / "relative/dir").mkdir(parents=True)  # a decoy: no documents
    baseline = cli("--config", str(config), "info", cwd=elsewhere)

    done = cli("--config", str(config), "info", cwd=elsewhere, ASKBACK_CORPUS_PATH="relative/dir")

    assert baseline.returncode == 0 and done.returncode == 0, said(baseline) + said(done)
    chunks = json.loads(done.stdout)["retriever"]
    assert chunks != json.loads(baseline.stdout)["retriever"]
    expected = cli(
        "--config", str(config), "info", cwd=elsewhere,
        ASKBACK_CORPUS_PATH=str(project / "relative/dir"),
    )  # fmt: skip
    assert chunks == json.loads(expected.stdout)["retriever"]


@pytest.mark.parametrize("missing", ["corpus_path", "intents_path"])
def test_the_simulator_has_no_default_corpus_or_intents(missing: str, project: Path) -> None:
    from askback_sim.engine import ConversationEngine

    config = AppConfig.load(_hr_project(project))
    (config.retrieval if missing == "corpus_path" else config.routing).pop(missing)
    with pytest.raises(ConfigError, match=missing):
        ConversationEngine.from_config(config)


def test_the_dashboard_reads_from_the_configs_folder(
    project: Path, elsewhere: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from askback.api.server import create_app

    config = AppConfig.load(_hr_project(project))
    config.evaluation["reports_dir"] = "shown"
    (project / "shown").mkdir()
    (project / "shown" / "mine.html").write_text("<p>from the project</p>", encoding="utf-8")
    monkeypatch.chdir(elsewhere)

    answer = TestClient(create_app(config)).get("/reports/mine.html")

    assert answer.status_code == 200 and "from the project" in answer.text


def test_a_symlinked_config_uses_the_folder_it_was_named_in(
    project: Path, elsewhere: Path
) -> None:
    target = write_config(project, dataset_dir="suites")
    link = elsewhere / "linked.yaml"
    link.symlink_to(target)
    assert AppConfig.load(link).base == elsewhere


def test_init_writes_paths_that_start_at_the_file_it_writes(elsewhere: Path) -> None:
    pytest.importorskip("httpx")
    (elsewhere / "sub").mkdir()
    suite = write_suite(elsewhere / "sub" / "suites")
    with toy_agent(fixed=True) as agent:
        written = cli("init", agent["url"], "--output", "sub/askback.yaml", cwd=elsewhere)
        assert "Wrote sub/askback.yaml" in written.stdout, said(written)
        done = cli("--config", "sub/askback.yaml", "eval", cwd=elsewhere)

    assert f"Suite file: {suite}" in done.stdout, said(done)
    assert "relative to this file" in (elsewhere / "sub/askback.yaml").read_text(encoding="utf-8")


# ----------------------------------------------------------- paths on the command line #


def test_eval_options_start_at_the_current_folder(project: Path, elsewhere: Path) -> None:
    config = write_config(project)
    write_suite(project / "suites", "the-configs")
    suite = write_suite(elsewhere / "suites", "the-current-folders")
    options = ["--dataset", "suites", "--reports-dir", "out", "--format", "json", "--name", "run"]

    done = cli("--config", str(config), "eval", *options, cwd=elsewhere)
    assert f"Suite file: {suite}" in done.stdout, said(done)
    assert (elsewhere / "out" / "run.json").is_file() and not (project / "out").exists()

    cli("--config", str(config), "baseline", "save", "--report", "out/run.json", "--output", "b.json", cwd=elsewhere)
    compared = cli(
        "--config", str(config), "eval", *options, "--compare-baseline", "--baseline", "b.json",
        cwd=elsewhere,
    )  # fmt: skip
    assert "Regression vs baseline (b.json)" in compared.stdout, said(compared)


def test_calibrate_records_start_at_the_current_folder(project: Path, elsewhere: Path) -> None:
    where = "examples/hr/calibration/seed.yaml"
    data = yaml.safe_load((REPO / where).read_text(encoding="utf-8"))
    data["records"] = data["records"][:4]
    (elsewhere / where).parent.mkdir(parents=True)
    (elsewhere / where).write_text(yaml.safe_dump(data), encoding="utf-8")

    done = cli("--config", str(write_config(project)), "calibrate", "--records", where, cwd=elsewhere)

    assert "Records: 4 from" in done.stdout, said(done)


def test_evaluates_dataset_argument_starts_at_the_current_folder(
    project: Path, elsewhere: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_suite(project / "suites", "the-configs")
    write_suite(elsewhere / "suites", "the-current-folders")
    monkeypatch.chdir(elsewhere)

    report = evaluate(
        write_config(project), dataset="suites",
        adapter=ScriptedAdapter(replies={}, default=ChatResponse(reply="hi", conversation_id="s")),
    )  # fmt: skip

    assert [c.case_id for c in report.cases] == ["the-current-folders"]


# ------------------------------------------------------- ASKBACK_HOME, and no config #


def test_askback_home_stops_a_run_that_loads_a_config(project: Path, elsewhere: Path) -> None:
    write_suite(project / "suites")
    done = cli("--config", str(write_config(project)), "eval", cwd=elsewhere, ASKBACK_HOME=str(project))
    assert done.returncode == 3, said(done)
    assert "ASKBACK_HOME" in done.stderr
    assert "now resolve from the config's folder" in done.stderr


def test_askback_home_stops_init_before_anything_is_sent(elsewhere: Path) -> None:
    pytest.importorskip("httpx")
    done = cli("init", "http://127.0.0.1:1/chat", cwd=elsewhere, ASKBACK_HOME=str(elsewhere))
    assert done.returncode == 3 and "ASKBACK_HOME" in done.stderr, said(done)
    assert "This sends at most" not in done.stdout


@pytest.mark.parametrize("home", ["", "set"])
def test_the_demo_runs_from_any_folder_and_reports_there(home: str, elsewhere: Path) -> None:
    env = {"ASKBACK_HOME": str(REPO)} if home else {}
    done = cli("eval", "--quiet", "--format", "json", "--name", "run", cwd=elsewhere, **env)
    assert done.returncode == 0, said(done)
    assert (elsewhere / "reports" / "run.json").is_file()


# --------------------------------------------------- a copy of a config, somewhere else #


def ci_judge_copy(source: Path, copy: Path) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ASKBACK_", "JUDGE_"))}
    env.update(
        JUDGE_PROVIDER="openai", JUDGE_BUDGET_USD="1",
        JUDGE_PRICE_PER_1K_PROMPT="0.1", JUDGE_PRICE_PER_1K_COMPLETION="0.1",
    )  # fmt: skip
    return subprocess.run(
        [sys.executable, str(REPO / "scripts/ci_judge_config.py"), str(source), str(copy)],
        env=env, cwd=REPO, capture_output=True, text=True,
    )  # fmt: skip


def test_the_ci_judge_copy_names_the_files_its_source_does(elsewhere: Path) -> None:
    source = REPO / "examples/hr/config.yaml"
    copy = elsewhere / "nightly.yaml"
    done = ci_judge_copy(source, copy)
    assert done.returncode == 0, said(done)

    def named(path: Path) -> list[Path]:
        config = AppConfig.load(path)
        e = config.evaluation
        values = [
            config.retrieval["corpus_path"], config.routing["intents_path"], e["dataset_dir"],
            e["calibration_records"], e["reports_dir"], e["baseline_path"], e["judge"]["cache_path"],
        ]  # fmt: skip
        return [(config.base / v).resolve() for v in values]

    assert named(copy) == named(source)
    # The variable still reaches the copy.
    assert "${ASKBACK_CORPUS_PATH:" in copy.read_text(encoding="utf-8")


def test_the_ci_judge_copy_refuses_a_path_it_cannot_write_in_full(
    project: Path, elsewhere: Path
) -> None:
    """Copied as it is, its relative default would start at the copy's folder."""
    value = "${SOME_FOLDER:here}/sub"
    for key, evaluation in {
        "evaluation.dataset_dir": {"dataset_dir": value},
        "evaluation.judge.cache_path": {"judge": {"cache_path": value}},
        "evaluation.citations.manifest": {"citations": {"manifest": value}},
    }.items():
        done = ci_judge_copy(write_config(project, **evaluation), elsewhere / "copy.yaml")

        assert done.returncode != 0 and key in done.stderr, (key, said(done))
        assert "Traceback" not in done.stderr
        assert not (elsewhere / "copy.yaml").exists()

"""The wire-format probe, run the way it is used: as a single file, away from this repository.

`tools/probe_agent.py` is emailed to whoever can reach an agent we cannot, so it has to
stand alone: nothing from this package, and nothing that only works from this checkout. Two
tests hold that line (an import scan, and a run in isolated mode from an empty directory),
and the rest run it against real servers over real sockets, because a probe checked only
against a mock proves it agrees with itself.

What is NOT asserted: that the probe's *draft* event classification is right. It prints
that draft marked "review before use", and against the example server it is wrong
(`tool_status` is picked as the content event). The probe's job is the transcript; the draft
is a convenience.
"""

from __future__ import annotations

import ast
import contextlib
import importlib.util
import json
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from optional_deps import requires

requires("socketio", extra="probe", test_module="tests/test_probe.py")
requires("websockets", extra="probe", test_module="tests/test_probe.py")
requires("flask_socketio", extra="socketio-server", test_module="tests/test_probe.py")

ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "tools" / "probe_agent.py"


def _load(path: Path, name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _probe(tmp_path: Path, *args: str) -> tuple[subprocess.CompletedProcess[str], dict[str, Any]]:
    """Run the probe in isolated mode (-I: no PYTHONPATH, no cwd on the path) from an empty dir."""
    out = tmp_path / "result.json"
    done = subprocess.run(
        [sys.executable, "-I", str(PROBE), *args, "-o", str(out)],
        capture_output=True, text=True, timeout=120, cwd=tmp_path, check=False,
    )  # fmt: skip
    return done, json.loads(out.read_text(encoding="utf-8"))


class TestStandalone:
    def test_it_imports_nothing_from_this_package(self) -> None:
        tree = ast.parse(PROBE.read_text(encoding="utf-8"))
        imported = {
            (node.module or "").split(".")[0] if isinstance(node, ast.ImportFrom) else alias.name.split(".")[0]
            for node in ast.walk(tree)
            if isinstance(node, (ast.Import, ast.ImportFrom))
            for alias in (node.names if isinstance(node, ast.Import) else [ast.alias(name="")])
        }
        assert not imported & {"askback", "askback_sim"}

    def test_it_runs_with_no_arguments_it_needs_and_says_what_is_missing(self, tmp_path: Path) -> None:
        done = subprocess.run(
            [sys.executable, "-I", str(PROBE)], capture_output=True, text=True, cwd=tmp_path, check=False
        )
        assert done.returncode == 2 and "url" in done.stderr


class TestOverHTTP:
    @pytest.fixture
    def toy(self) -> Iterator[int]:
        agent = _load(ROOT / "examples" / "toy-agent" / "agent.py", "probe_test_toy_agent")
        server = agent.make_server(0, fixed=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        yield int(server.server_port)
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    def test_it_finds_the_request_shape_the_agent_accepts(self, toy: int, tmp_path: Path) -> None:
        done, result = _probe(tmp_path, f"http://127.0.0.1:{toy}/chat", "How many days of annual leave?")

        assert done.returncode == 0 and "SUCCESS over http" in done.stdout
        assert result["accepted"]["request_shape"] == "query", "the toy agent takes {query: ...}"
        # It tried `message` first and was refused: the transcript of that is what it is for.
        assert result["attempts"][0]["response"]["status"] == 422
        assert "24 days" in json.dumps(result["accepted"]["response"]["body"])


class TestOverSocketIO:
    @pytest.fixture
    def agent(self) -> Iterator[Any]:
        module = _load(ROOT / "examples" / "socketio-agent" / "server.py", "probe_test_sio_server")
        # `message` is the first event name the probe tries, which keeps this to one attempt.
        server = module.AgentServer(event="message")
        server.port = server.start()
        yield server
        server.stop()

    def test_it_finds_the_namespace_event_and_payload_and_records_every_event(
        self, agent: Any, tmp_path: Path
    ) -> None:
        done, result = _probe(
            tmp_path, f"http://127.0.0.1:{agent.port}", "hello", "--socketio",
            "--namespace", "/chat", "--quiet-after", "1",
        )  # fmt: skip

        assert done.returncode == 0, done.stdout + done.stderr
        accepted = result["accepted"]
        assert (accepted["namespace"], accepted["emit_event"], accepted["payload_shape"]) == (
            "/chat", "message", "message",
        )
        # The catch-all handler recorded every event by name: this is the transcript that
        # makes the agent's event vocabulary knowable without reading its source.
        assert [e["event"] for e in result["events"]] == ["routing", "tool_status", "typing", "reply", "done"]
        assert agent.state.received == [(agent.state.connects[0], "hello")]

    def test_an_endpoint_that_refuses_every_shape_is_exit_1_with_each_refusal_written_down(
        self, agent: Any, tmp_path: Path
    ) -> None:
        # The example server has no HTTP /chat route, so every request shape gets a 404:
        # a failure that is fast (a closed port is slow to refuse on some platforms).
        done, result = _probe(tmp_path, f"http://127.0.0.1:{agent.port}/chat", "hi")

        assert done.returncode == 1 and "FAILED to get a reply over http" in done.stdout
        assert result["accepted"] is None
        assert {a["response"]["status"] for a in result["attempts"]} == {404}
        assert len(result["attempts"]) == 8, "every shape was tried and its refusal recorded"

    def test_a_wrong_namespace_is_reported_with_a_hint_not_a_silent_success(
        self, agent: Any, tmp_path: Path
    ) -> None:
        done, result = _probe(
            tmp_path, f"http://127.0.0.1:{agent.port}", "hello", "--socketio",
            "--namespace", "/nope", "--quiet-after", "1",
        )  # fmt: skip

        assert done.returncode == 1 and result["accepted"] is None
        assert agent.state.received == [], "nothing was delivered to a namespace that does not exist"


# --------------------------------------------------------------------------- #
# F8 and F45: fields the agent needs, and replies that stopped early
# --------------------------------------------------------------------------- #

Reply = Callable[[BaseHTTPRequestHandler, dict[str, Any]], None]


@contextlib.contextmanager
def _serving(reply: Reply) -> Iterator[str]:
    """A real server whose reply to each JSON body is written by `reply`."""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self) -> None:  # noqa: N802 - the name http.server looks for
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            with contextlib.suppress(ConnectionError):  # the probe hangs up on a cut reply
                reply(self, body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/chat"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _send(
    handler: BaseHTTPRequestHandler, raw: bytes, *, kind: str = "application/json",
    status: int = 200, length: int | None = None,
) -> None:  # fmt: skip
    handler.send_response(status)
    handler.send_header("Content-Type", kind)
    handler.send_header("Content-Length", str(len(raw) if length is None else length))
    handler.end_headers()
    handler.wfile.write(raw)
    if length is not None:
        handler.close_connection = True


class TestExtraFields:
    """F8: an agent that needs `model`, or streams unless told not to, could not be probed."""

    @staticmethod
    def _needs_model(handler: BaseHTTPRequestHandler, body: dict[str, Any]) -> None:
        if body.get("model") != "llama3" or body.get("stream") is not False:
            _send(handler, b'{"error": "model is required"}', status=400)
        else:
            _send(handler, json.dumps({"got": body}).encode())

    def test_given_fields_are_sent_with_every_shape(self, tmp_path: Path) -> None:
        with _serving(self._needs_model) as url:
            bare, _ = _probe(tmp_path, url, "hi")
            done, result = _probe(tmp_path, url, "hi", "--field", "model=llama3", "--field", "stream=false")
        assert bare.returncode == 1
        assert done.returncode == 0, done.stdout + done.stderr
        # `false` is JSON, so it is sent as a boolean; `llama3` is not, so it is sent as text.
        assert result["accepted"]["request_body"] == {"message": "hi", "model": "llama3", "stream": False}

    @pytest.mark.parametrize("field", ["message=x", "messages=[]", "nonsense", "=x"])
    def test_a_field_that_would_replace_the_question_or_is_malformed_is_refused(
        self, field: str, tmp_path: Path
    ) -> None:
        done = subprocess.run(
            [sys.executable, "-I", str(PROBE), "http://127.0.0.1:9/chat", "hi", "--field", field],
            capture_output=True, text=True, cwd=tmp_path, check=False,
        )  # fmt: skip
        assert done.returncode == 2 and "--field" in done.stderr
        assert not list(tmp_path.iterdir()), "nothing was sent, so nothing was recorded"

    def test_a_given_session_id_replaces_the_made_up_one(self, tmp_path: Path) -> None:
        def wants_session(handler: BaseHTTPRequestHandler, body: dict[str, Any]) -> None:
            _send(handler, json.dumps({"got": body}).encode(), status=200 if "session_id" in body else 422)

        with _serving(wants_session) as url:
            _, result = _probe(tmp_path, url, "hi", "--field", "session_id=mine")
        assert result["accepted"]["request_body"]["session_id"] == "mine"


class TestWhereTheReplyEnded:
    """F45: any 2xx was SUCCESS, and text that was not JSON was cut at 4000 characters, unsaid."""

    @staticmethod
    def _lines(count: int) -> bytes:
        return b"".join(json.dumps({"n": n, "piece": "x" * 40}).encode() + b"\n" for n in range(count))

    def test_a_long_stream_is_kept_whole_and_is_not_called_a_success(self, tmp_path: Path) -> None:
        raw = self._lines(400)
        assert len(raw) > 4000
        with _serving(lambda h, _: _send(h, raw, kind="text/event-stream")) as url:
            done, result = _probe(tmp_path, url, "hi")
        assert done.returncode == 0
        assert "STREAM RECORDED" in done.stdout and "SUCCESS" not in done.stdout
        assert "not confirmed" in done.stdout, "a closed connection does not show the reply finished"
        response = result["accepted"]["response"]
        assert response["body"]["_non_json_text"] == raw.decode()
        assert (response["bytes_read"], response["ended"]) == (len(raw), "complete")

    @pytest.mark.parametrize(
        ("fault", "ended"), [("drop", "connection dropped"), ("stall", "deadline")]
    )
    def test_a_stream_cut_short_is_exit_1_and_keeps_what_arrived(
        self, fault: str, ended: str, tmp_path: Path
    ) -> None:
        agent = _load(ROOT / "examples" / "streaming-agent" / "server.py", "probe_test_streaming")
        server = agent.make_server(0, fault=fault)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            done, result = _probe(
                tmp_path, f"http://127.0.0.1:{server.server_port}/ndjson", "return", "--timeout", "2"
            )
        finally:
            server.RequestHandlerClass.stopping.set()
            server.shutdown()
            server.server_close()
        assert done.returncode == 1 and "CUT" in done.stdout and "SUCCESS" not in done.stdout
        assert result["accepted"] is None
        response = result["unusable"]["response"]
        assert response["ended"] == ended
        assert "You " in response["body"]["_non_json_text"], "what did arrive is still recorded"

    def test_a_body_shorter_than_it_promised_is_cut_even_if_it_parses(self, tmp_path: Path) -> None:
        with _serving(lambda h, _: _send(h, b'{"reply": "hi"}', length=500)) as url:
            done, result = _probe(tmp_path, url, "hi")
        assert done.returncode == 1 and result["accepted"] is None
        assert result["unusable"]["response"]["ended"] == "connection dropped"

    def test_a_reply_over_the_size_limit_says_so(self, tmp_path: Path) -> None:
        with _serving(lambda h, _: _send(h, self._lines(30_000))) as url:
            done, result = _probe(tmp_path, url, "hi")
        assert done.returncode == 1 and "size limit" in done.stdout
        assert result["unusable"]["response"]["ended"] == "size limit"

    @pytest.mark.parametrize("raw", [b"<html><body>Sign in</body></html>", b""])
    def test_a_200_that_is_not_a_reply_is_unreadable(self, raw: bytes, tmp_path: Path) -> None:
        with _serving(lambda h, _: _send(h, raw, kind="text/html")) as url:
            done, result = _probe(tmp_path, url, "hi")
        assert done.returncode == 1 and "UNREADABLE" in done.stdout
        assert len(result["attempts"]) == 1, "the agent answered; it is not asked seven more times"

    def test_one_complete_json_object_is_still_a_success(self, tmp_path: Path) -> None:
        with _serving(lambda h, _: _send(h, b'{"reply": "hi"}')) as url:
            done, result = _probe(tmp_path, url, "hi")
        assert done.returncode == 0 and "SUCCESS over http" in done.stdout
        assert result["accepted"]["response"]["ended"] == "complete"

    def test_discover_does_not_stop_at_a_page_that_is_not_a_reply(self, tmp_path: Path) -> None:
        def site(handler: BaseHTTPRequestHandler, _: dict[str, Any]) -> None:
            if handler.path == "/api/query":
                _send(handler, b'{"reply": "hi"}')
            else:
                _send(handler, b"<html>home</html>", kind="text/html")

        with _serving(site) as url:
            done, result = _probe(tmp_path, url.removesuffix("/chat"), "hi", "--discover")
        assert done.returncode == 0 and result["accepted"]["url"].endswith("/api/query")


class TestRepliesThatNeverGoQuiet:
    """The same fault on the other transports: the time limit ran out and it was a success."""

    def test_socketio_still_sending_at_the_limit_is_cut(self, tmp_path: Path) -> None:
        module = _load(ROOT / "examples" / "socketio-agent" / "server.py", "probe_test_sio_chatty")
        server = module.AgentServer(event="other")
        stop = threading.Event()

        @server.sio.on("message", namespace="/chat")
        def forever(_: Any) -> None:
            while not stop.wait(0.1):
                module.emit("chunk", {"text": "more "})

        port = server.start()
        try:
            done, result = _probe(
                tmp_path, f"http://127.0.0.1:{port}", "hi", "--socketio", "--namespace", "/chat",
                "--timeout", "3", "--quiet-after", "1",
            )  # fmt: skip
        finally:
            stop.set()
            server.stop()
        assert done.returncode == 1 and "CUT" in done.stdout
        assert result["accepted"] is None and result["unusable"]["ended"] == "deadline"

    def test_websocket_still_sending_at_the_limit_is_cut(self, tmp_path: Path) -> None:
        from websockets.exceptions import ConnectionClosed
        from websockets.sync.server import serve

        stop = threading.Event()

        def forever(socket: Any) -> None:
            with contextlib.suppress(ConnectionClosed):
                while not stop.wait(0.1):
                    socket.send('{"piece": "more"}')

        with serve(forever, "127.0.0.1", 0) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                port = server.socket.getsockname()[1]
                done, result = _probe(
                    tmp_path, f"ws://127.0.0.1:{port}", "hi", "--timeout", "2", "--quiet-after", "1"
                )
            finally:
                stop.set()
                server.shutdown()
        assert done.returncode == 1 and "CUT" in done.stdout
        assert result["accepted"] is None and result["unusable"]["ended"] == "deadline"

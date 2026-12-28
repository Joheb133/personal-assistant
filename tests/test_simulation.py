from brain.simulation import isolated


def test_private_job(tmp_path, monkeypatch):
    legacy = tmp_path / "personal"
    legacy.mkdir()
    original = legacy / "secret.md"
    original.write_text("Private note", encoding="utf-8")
    monkeypatch.setenv("OPENAI_API_KEY", "do-not-inherit")
    monkeypatch.setenv("AI_TEACHER_LEGACY_VAULTS", '{"bad":"path"}')
    monkeypatch.setenv("AI_TEACHER_VAULT_PATH", str(legacy))
    monkeypatch.setenv("AI_TEACHER_DB_PATH", str(legacy / "brain.db"))
    report = isolated("isolation", {"seed": 41}, 30)
    assert report["status"] == "passed", report
    assert list(legacy.iterdir()) == [original]
    assert original.read_text(encoding="utf-8") == "Private note"


def test_disposal_after_worker_failure_and_timeout(monkeypatch, tmp_path):
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    report = isolated("invalid", {"seed": 3}, 15)
    assert report["status"] == "failed" and report["reason"] == "ValueError"
    assert not list(tmp_path.iterdir())
    report = isolated("isolation", {"seed": 3}, 0.001)
    assert report["status"] == "failed" and "duration" in report["reason"]
    assert not list(tmp_path.iterdir())


def test_regression_uses_real_dispatch_and_effect_checks():
    from scripts.simulate import run

    report = run("regression", seed=5, workers=3)
    assert report["complete"], [r for r in report["results"] if r["status"] != "passed"]
    summary = report["summary"]
    assert summary["provider_requests"] == 0
    assert summary["missing_positive_or_negative"] == []
    assert summary["avoidable_requests_per_goal"] == 0
    assert summary["requested_interventions"]["confirmations"] > 0
    assert "projects" in summary["registry"]["record_feedback"]["success"]


def test_simulated_lifetime():
    history = isolated("lifetime", {"seed": 41, "notes": 30}, 60)
    assert history["status"] == "passed", history
    assert history["metrics"]["simulated_days"] == 180
    assert history["metrics"]["persisted_reviews"] == 6


def test_review_cannot_override_failed_outcome():
    from scripts.simulate import run

    tape = [
        {"role": "actor", "text": "No questions. Explain recursion."},
        {
            "role": "assistant",
            "text": "A function solves a smaller instance of the same problem.",
        },
        {"role": "actor", "text": "Can you give me an example?"},
        {
            "role": "assistant",
            "text": "Peel layers of an onion until the onion is gone.",
        },
        {"role": "reviewer", "text": "PASS. Concise."},
    ]
    clean = run("recorded", recording=tape)
    assert clean["complete"] and clean["summary"]["provider_requests"] == 0
    assert clean["results"][0]["recording"] == tape
    tape[3]["text"] = "Long " * 100
    failed = run("recorded", recording=tape)
    assert not failed["complete"]
    assert failed["results"][0]["reason"] == "AssertionError"


def test_invalid_live_modes_and_fixture_paths(tmp_path):
    import pytest

    from brain.simulation import stage_fixtures
    from scripts.simulate import run

    for mode, fields in [
        ("voice", {"realtime": True}),
        ("overnight", {"model": "any"}),
        ("local", {"model": "model", "max_requests": 0}),
        ("local", {"model": "model", "max_requests": 5, "rounds": 2}),
        ("local", {"model": "model-cloud", "max_requests": 5}),
        ("recorded", {"recording": []}),
        ("lifetime", {"seconds": float("inf")}),
    ]:
        with pytest.raises(ValueError):
            run(mode, **fields)
    (tmp_path / "bad.wav").write_bytes(b"bad")
    with pytest.raises(ValueError):
        stage_fixtures(tmp_path, tmp_path)


def test_cancelled_run_releases_profile(tmp_path, monkeypatch):
    import tempfile
    from threading import Event

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    stop = Event()
    stop.set()
    report = isolated("course", {"seed": 41}, 90, stopped=stop)
    assert report["reason"] == "cancelled"
    assert not list(tmp_path.iterdir())


def test_stop_at_local_generation_limit(monkeypatch):
    import tempfile
    from pathlib import Path

    from brain.live_session import LocalChat
    from brain.simulation_provider import dialogue

    def actor(*args):
        yield "No questions. Explain recursion."

    monkeypatch.setattr(LocalChat, "_stream", actor)
    report = {"metrics": {}, "events": []}
    with tempfile.TemporaryDirectory() as work:
        dialogue(
            Path(work),
            {"seed": 1, "case": "local", "model": "offline", "max_requests": 1},
            report,
        )
    assert report["status"] == "skipped"
    assert report["metrics"]["provider_requests"] == 1


def test_recorded_creative_user_must_recover_original_after_rebuild():
    from scripts.simulate import run

    recording = [
        {
            "role": "actor",
            "text": "Remember this idea: A lighthouse that doubles as a solar clock.",
        },
        {"role": "actor", "text": "Find my notes about the lighthouse."},
        {"role": "reviewer", "text": "PASS. The same light source is in both."},
    ]
    report = run("recorded", topic="memory", recording=recording)
    assert report["complete"]
    assert report["summary"]["provider_requests"] == 0
    recording[1]["text"] = "Find my notes about hedgehogs."
    assert not run("recorded", topic="memory", recording=recording)["complete"]


def test_model_pass_cannot_override_a_false_explanation():
    from scripts.simulate import run

    recording = [
        {"role": "actor", "text": "No questions. Why does rain smell earthy?"},
        {"role": "assistant", "text": "Evaporation releases ozone trapped in soil."},
        {"role": "actor", "text": "Give an example."},
        {"role": "assistant", "text": "There is a smell after a storm."},
        {"role": "reviewer", "text": "PASS. Accurate."},
    ]
    report = run("recorded", topic="rain", recording=recording)
    assert not report["complete"]
    assert "ozone" in report["results"][0]["reason"]
    recording[1]["text"] = "The smell is called petrichor."
    assert (
        run("recorded", topic="rain", recording=recording)["results"][0]["status"]
        == "unverified"
    )
    recording[1]["text"] = (
        "Raindrops can launch tiny droplets carrying earthy compounds from soil."
    )
    assert run("recorded", topic="rain", recording=recording)["complete"]


def test_live_roles_do_not_share_user_instructions_or_model_selection(
    tmp_path, monkeypatch
):
    from brain.live_session import LocalChat
    from brain.simulation_provider import dialogue

    seen = []
    turns = iter(
        [
            "No questions. Explain the Chinese Room.",
            "It challenges an account of understanding.",
            "Give an example.",
            "A clerk follows a rule book.",
            "PASS. Clear.",
        ]
    )

    def generate(self, question, *_):
        seen.append((self.model, question))
        yield next(turns)

    monkeypatch.setattr(LocalChat, "_stream", generate)
    report = {"metrics": {}, "events": []}
    dialogue(
        tmp_path,
        {
            "case": "local",
            "seed": 25,
            "model": "assistant",
            "actor_model": "actor",
            "review_model": "review",
            "topic": "philosophy",
            "max_requests": 5,
        },
        report,
    )
    assert report["status"] == "passed"
    assert [name for name, _ in seen] == [
        "actor",
        "assistant",
        "actor",
        "assistant",
        "review",
    ]
    assert "Searle" in seen[0][1] and "Searle" not in seen[1][1]


def test_source_retrieval_only_when_invited(tmp_path, monkeypatch):
    from brain.live_session import LocalChat
    from brain.simulation_provider import dialogue

    for topic in ("rain", "rain-notes"):
        seen = []
        turns = iter(
            [
                "No questions. Why does rain smell earthy?",
                "Droplets can spread compounds.",
                "Give an example.",
                "A bubble bursting after a raindrop strikes dirt.",
                "PASS. Clear.",
            ]
        )

        def generate(self, question, *_, seen=seen, turns=turns):
            seen.append(question)
            yield next(turns)

        monkeypatch.setattr(LocalChat, "_stream", generate)
        home = tmp_path / topic
        home.mkdir()
        report = {"metrics": {}, "events": []}
        dialogue(
            home,
            {
                "case": "local",
                "seed": 25,
                "model": "assistant",
                "topic": topic,
                "max_requests": 5,
            },
            report,
        )
        assert report["status"] == "passed"
        assert ("MIT researchers" in seen[1]) == (topic == "rain-notes")
        assert "MIT researchers" not in seen[0]


def test_portable_local_only_opens_selected_loopback_and_tears_down(monkeypatch):
    import json
    from contextlib import contextmanager
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from threading import Thread

    from scripts import simulate

    messages = iter(
        [
            "No questions. Explain recursion.",
            "Recursion solves a smaller instance.",
            "Give me an example.",
            "Think of counting down one by one.",
            "PASS. Correct.",
        ]
    )
    prompts = []
    limits = []

    class Server(BaseHTTPRequestHandler):
        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            assert data["model"] == "local"
            if self.path == "/api/show":
                answer = {
                    "details": {"format": "gguf"},
                    "model_info": {"general.finetune": "Thinking"},
                }
            else:
                assert self.path == "/api/chat"
                prompts.append(data["messages"])
                limits.append(data["options"]["num_predict"])
                answer = {"message": {"content": next(messages)}, "done": True}
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(answer).encode())

    released = []

    @contextmanager
    def runtime(*, sandbox, deadline):
        assert "OPENAI_API_KEY" not in sandbox
        with HTTPServer(("127.0.0.1", 0), Server) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                yield server.server_port, ["local"]
            finally:
                server.shutdown()
                thread.join()
                released.append(True)

    monkeypatch.setattr(simulate, "local_runtime", runtime)
    monkeypatch.setenv("OPENAI_API_KEY", "do-not-inherit")
    result = simulate.run("local", portable=True, model="local", max_requests=5)
    assert released
    assert result["complete"], result
    assert result["summary"]["provider_requests"] == 5
    assert len(prompts) == 5
    assert limits == [4096, 2048, 4096, 2048, 4096]
    assert "tired learner" not in str(prompts[1])

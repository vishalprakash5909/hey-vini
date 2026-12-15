import json
import pytest
from heyvini import chat as C


def runner(answer="Hello there.", code=0, calls=None, raw=None):
    def run(cmd, cwd, timeout, stdin):
        if calls is not None:
            calls.append((cmd, cwd, timeout, stdin))
        return code, raw if raw is not None else json.dumps({"is_error": False, "result": answer})
    return run


def mk(**kw):
    t = [1000.0]
    c = C.Chat({"folder": "/tmp/vini-chat-test", **kw.pop("cfg", {})}, runner=kw.pop("runner", runner()), clock=lambda: t[0])
    c.t = t
    return c


def test_claude_gets_no_tools_no_mcp_no_settings_and_the_question_on_stdin():
    calls = []
    c = mk(runner=runner("Because of scattering.", calls=calls), cfg={"apps": False})
    assert c.ask("why is the sky blue") == "Because of scattering."
    cmd, cwd, timeout, stdin = calls[0]
    assert cmd[0] == "claude" and "-p" in cmd
    assert cmd[cmd.index("--tools") + 1] == "" and "--no-session-persistence" in cmd
    assert cmd[cmd.index("--setting-sources") + 1] == "" and cmd[cmd.index("--mcp-config") + 1] == '{"mcpServers":{}}'
    assert "--allowedTools" not in cmd and "Bash" not in " ".join(cmd)
    assert stdin.endswith("Vi: why is the sky blue\nVini:") and cwd.endswith("vini-chat-test")


def test_history_is_remembered_for_followups_then_forgotten():
    calls = []
    c = mk(runner=runner("About ninety three million miles.", calls=calls), cfg={"memory_s": 600, "followup_s": 30})
    c.history.append((1000.0, "how far is the sun", "Far."))
    c.t[0] += 20
    assert c.active()
    c.ask("and the moon")
    assert "Vi: how far is the sun\nVini: Far.\nVi: and the moon" in calls[0][3]
    c.t[0] += 100
    assert not c.active()
    c.t[0] += 600
    c.ask("new topic")
    assert "how far is the sun" not in calls[-1][3]


def test_history_is_capped_to_six_turns():
    c = mk()
    for i in range(10):
        c.ask(f"q{i}")
        c.t[0] += 1
    assert len(c.history) == 6 and c.history[0][1] == "q4"


def test_reply_is_cleaned_for_speech():
    out = C.clean_reply("**Sure!** Here is a list:\n- one\n- two\n```rm -rf /```\nSee https://x.y/z `now` \U0001F600")
    assert "*" not in out and "http" not in out and "`" not in out and "rm -rf" not in out and "\U0001F600" not in out
    assert "one" in out and "two" in out


def test_long_reply_is_cut_at_a_sentence():
    text = ("This is a sentence that goes on. " * 40).strip()
    out = C.clean_reply(text, 200)
    assert len(out) <= 200 and out.endswith(".")


@pytest.mark.parametrize("text,after_wake,ok", [
    ("why is the sky blue", False, True), ("what time is it in london", False, True),
    ("hello", True, True), ("hello", False, False), ("[Music]", True, False), ("(phone ringing)", True, False),
    ("Thank you.", True, False), ("thanks for watching", False, False), ("", True, False), ("you", True, False),
])
def test_what_is_worth_sending_to_claude(text, after_wake, ok):
    assert C.looks_like_speech(text, after_wake) is ok


def test_failures_are_spoken_plainly_and_never_raise():
    assert "log in again" in mk(runner=runner(code=1, raw="OAuth session expired")).ask("hi there friend")
    assert "internet" in mk(runner=runner(code=1, raw="boom")).ask("hi there friend")
    assert "internet" in mk(runner=runner(raw="not json at all")).ask("hi there friend")
    assert "internet" in mk(runner=runner(raw=json.dumps({"is_error": True, "result": "x"}))).ask("hi there friend")

    def slow(*a):
        import subprocess
        raise subprocess.TimeoutExpired("claude", 40)

    def missing(*a):
        raise FileNotFoundError("claude")
    assert "too long" in mk(runner=slow).ask("hi there friend")
    assert "can't find Claude" in mk(runner=missing).ask("hi there friend")


def test_ignore_marker_and_empty_answers():
    c = mk(runner=runner("IGNORE"))
    assert c.ask("some tv dialogue here") == "" and c.history == []
    assert "don't have an answer" in mk(runner=runner("***")).ask("what is this")


def test_question_text_is_cleaned_and_limited():
    calls = []
    c = mk(runner=runner(calls=calls))
    c.ask("hello\n\nthere\x00 " + "x" * 1000)
    q = calls[0][3].splitlines()[-2]
    assert "\x00" not in q and len(q) <= 400 + 4


def _spy():
    calls = []

    def runner(cmd, cwd, timeout, stdin):
        calls.append((cmd, cwd, timeout))
        return 0, json.dumps({"result": "ok then."})
    return runner, calls


def _root(tmp_path):
    for app, files in {"8307-ai-trading": ["scripts/api.sh"], "8308-expense-tracker": ["bot/ask"], "8301-finance-planner": [],
                       "8303-family-photos": ["scripts/api.sh"], "8304-family-docs": [], "9999-brand-new-app": ["bot/ask"]}.items():
        for f in files:
            p = tmp_path / "apps" / app / f
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("#!/bin/sh\n")
        (tmp_path / "apps" / app).mkdir(parents=True, exist_ok=True)
    (tmp_path / "apps" / "_template").mkdir()
    return tmp_path


def test_every_app_is_covered_including_new_ones_and_only_read_only_commands_are_allowed(tmp_path):
    root = _root(tmp_path)
    sc = C.apps_scope({}, root=str(root))
    bash = [a for a in sc["allow"] if a.startswith("Bash(")]
    helpers = [a for a in bash if "docker" not in a]
    assert any("8307-ai-trading/scripts/api.sh GET:*" in a for a in helpers)
    assert any("8308-expense-tracker/bot/ask:*" in a for a in helpers)
    assert any("9999-brand-new-app/bot/ask:*" in a for a in helpers)         # a brand-new app is picked up with no code change
    assert any("8303-family-photos/scripts/api.sh GET:*" in a for a in helpers)      # nothing is private by default (Vi: nothing blocked)
    assert sorted(a for a in bash if "docker" in a) == sorted(["Bash(docker ps:*)", "Bash(docker logs --tail:*)", "Bash(docker stats --no-stream:*)", "Bash(docker compose ps:*)"])
    assert not any(x in " ".join(bash) for x in (" rm", "POST", "exec", "restart", "up -d", "cat ", "(tail", "curl", "sh -c"))
    assert all(a in ("Grep", "Glob") or a.startswith(("Read(", "Bash(")) for a in sc["allow"])
    assert f"Read(/{root}/**)" in sc["allow"]                                  # the whole drive is readable
    assert "8301-finance-planner" in sc["prompt"] and "9999-brand-new-app" in sc["prompt"] and "_template" not in sc["prompt"]


def test_only_credentials_and_all_writes_are_denied(tmp_path):
    sc = C.apps_scope({}, root=str(_root(tmp_path)))
    d = sc["deny"]
    for needle in ("**/.env", "**/runtime.env", "**/*token*", "**/*secret*", "**/*.pem", "/vault/**", "**/.git/**"):
        assert any(needle in x for x in d), needle
    for tool in ("Edit", "Write", "WebFetch", "Agent"):
        assert tool in d
    assert not any(x.endswith(("/security/**)", "/infra/**)", "/family-docs/**)")) for x in d)     # nothing but credentials is closed
    assert not any("8303" in x or "8304" in x for x in d)


def test_one_app_can_still_be_closed_in_config_and_apps_can_be_switched_off(tmp_path):
    root = _root(tmp_path)
    sc = C.apps_scope({"private_apps": ["8304-family-docs", "8303-family-photos"]}, root=str(root))
    assert not any("8303-family-photos/scripts/api.sh" in a for a in sc["allow"])
    assert any("8304-family-docs/**" in x for x in sc["deny"]) and "Private, not readable" in sc["prompt"]
    assert C.apps_scope({"apps": False}, root=str(root)) is None
    assert C.apps_scope({}, root=str(tmp_path / "nowhere")) is None


def test_the_claude_command_uses_those_permissions_and_no_settings(tmp_path):
    runner, calls = _spy()
    c = C.Chat({}, runner=runner)
    c.ask("How is my AI trader doing?")
    cmd, cwd, timeout = calls[0]
    assert cmd[cmd.index("--tools") + 1] == "Bash,Read,Grep,Glob" and "--allowedTools" in cmd and "--disallowedTools" in cmd
    assert cmd[cmd.index("--setting-sources") + 1] == "" and "--no-session-persistence" in cmd
    assert cwd.endswith("/apps") and timeout == 80
    runner2, calls2 = _spy()
    C.Chat({"apps": False}, runner=runner2).ask("why is the sky blue")
    c2 = calls2[0][0]
    assert c2[c2.index("--tools") + 1] == "" and "--allowedTools" not in c2 and calls2[0][2] == 40


def test_tool_env_adds_the_places_docker_lives_even_when_launchd_gives_a_short_path(monkeypatch):
    monkeypatch.setenv("PATH", "/opt/homebrew/bin:/usr/bin:/bin")        # exactly what the launchd agent has
    parts = C.tool_env()["PATH"].split(":")
    assert "/usr/local/bin" in parts and parts[:3] == ["/opt/homebrew/bin", "/usr/bin", "/bin"]

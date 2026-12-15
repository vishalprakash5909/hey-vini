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
    c = mk(runner=runner("Because of scattering.", calls=calls))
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


@pytest.mark.parametrize("q,scope", [("How is my AI trader doing?", "ai-trading"), ("what is my portfolio worth", "ai-trading"),
                                     ("how much did I spend on food this month", "expense-tracker"), ("why is the sky blue", None),
                                     ("tell me a joke", None)])
def test_questions_about_vis_apps_get_that_apps_read_only_scope(q, scope):
    assert C.scope_for(q) == scope


def test_app_question_runs_in_the_app_folder_with_only_the_read_only_command():
    runner, calls = _spy()
    c = C.Chat({}, runner=runner)
    c.ask("How is my AI trader doing?")
    cmd, cwd, timeout = calls[0]
    assert cwd == "/Volumes/Expansion/apps/8307-ai-trading" and timeout == 80
    assert cmd[cmd.index("--tools") + 1] == "Bash"
    assert cmd[cmd.index("--allowedTools") + 1:cmd.index("--allowedTools") + 3] == ["Bash(scripts/api.sh GET:*)", "Bash(./scripts/api.sh GET:*)"]
    assert "--setting-sources" in cmd and cmd[cmd.index("--setting-sources") + 1] == ""
    assert "--no-session-persistence" in cmd and not any("POST" in a or "Edit" in a or "Write" in a for a in cmd if a.startswith("Bash(") or a in ("Edit", "Write"))


def test_plain_question_still_has_no_tools_and_app_access_can_be_switched_off():
    runner, calls = _spy()
    C.Chat({}, runner=runner).ask("why is the sky blue")
    cmd, cwd, timeout = calls[0]
    assert cmd[cmd.index("--tools") + 1] == "" and "--allowedTools" not in cmd and timeout == 40
    runner2, calls2 = _spy()
    C.Chat({"apps": False}, runner=runner2).ask("How is my AI trader doing?")
    assert calls2[0][0][calls2[0][0].index("--tools") + 1] == ""

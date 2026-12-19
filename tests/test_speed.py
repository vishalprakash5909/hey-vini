from heyvini import hindi
from heyvini.chat import needs_apps


def test_plain_english_sentences_skip_the_big_model_but_hindi_does_not():
    assert hindi.clearly_english("why is the sky blue today")
    assert hindi.clearly_english("what is the capital of France")
    for t in ["light band karo", "kitchen ki light band karo please", "आवाज़ बढ़ाओ", "Vazbaral", "excuse me", "tv chalu karo please now"]:
        assert not hindi.clearly_english(t), t


def test_general_questions_use_the_fast_path_and_personal_ones_keep_the_app_tools():
    names = ["8300-dashboard", "8310-expense-tracker", "8320-ai-trading"]
    for q in ["why is the sky blue", "tell me a joke", "what is the capital of France", "how far is the moon"]:
        assert not needs_apps(q, names), q
    for q in ["how much did I spend last month", "is my server running", "what is in my notes", "how is ai trading doing", "show docker containers", "what ideas do I have"]:
        assert needs_apps(q, names), q


def test_the_chat_fast_path_drops_the_tools_and_uses_the_fast_model():
    import json
    from heyvini.chat import Chat
    seen = []

    def runner(cmd, cwd, timeout, stdin):
        seen.append(cmd)
        return 0, json.dumps({"result": "Because of the way air scatters light."})
    c = Chat({"apps": True}, runner=runner)
    c.ask("why is the sky blue")
    assert "--allowedTools" not in seen[0] and seen[0][seen[0].index("--tools") + 1] == "" and seen[0][seen[0].index("--model") + 1] == "claude-haiku-5-5"
    c.ask("how much did I spend last month")
    assert "--allowedTools" in seen[1] and "--model" not in seen[1]
    c2 = Chat({"apps": True, "fast_path": False}, runner=runner)
    c2.ask("why is the sky blue")
    assert "--allowedTools" in seen[2]

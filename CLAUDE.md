# Claude notes: Hey Vini (apps/8325-hey-vini)
- The assistant is always called **Vini**. Zero spend: free/local only (whisper.cpp, macOS `say`, local Ollama).
- Native macOS launchd agent (needs the mic), NOT Docker. Vi runs `bin/install-agent.sh`; Claude does not install/restart it.
- No secrets in this app. TV IP/MAC live in git-ignored `config.local.toml`; `config.example.toml` is committed.
- Spoken text must never reach a shell: ADB args are argv lists, search text is percent-encoded and single-quoted (see tests).
- Keep the action list in `intent.ACTIONS` closed; LLM output is validated. Logs hold actions, never the spoken words.
- Chat (chat.py): any non-command goes to `claude -p` with NO tools, no MCP, `--setting-sources ""`, `--no-session-persistence`, cwd ~/Library/Caches/hey-vini/chat (so this drive's CLAUDE.md is not loaded); history is kept in memory only. Answers are only spoken, never executed. Tests use `FakeChat`, never the real Claude.
- Hindi: stt.Multi runs a second whisper-server (models/ggml-small.bin, on demand, unloaded after 5 min idle; missing file = off) to re-listen to non-command clips; hindi.py maps a closed list of Hindi/Hinglish phrases to English commands that still go through intent.parse; Hindi answers are spoken by macOS Lekha (speak.pick_voice). Tests fake Multi.
- Tests: `bin/heyvini test` (474). After changes: update docs/Hey-Vini-Plan.html+pdf, claude/memory files, then scripts/github/publish-app.sh 8325-hey-vini.

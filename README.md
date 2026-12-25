# Hey Vini

Local, zero-cost voice control for a Google TV (TCL C72K "Living Room TV 2") from a Mac: say **"Hey Vini, turn off the TV"**.
Audio is processed on the Mac only (never stored or sent anywhere). Part of the home-server drive (port 8325, no web page, no network listener).

Pipeline: input device (config) -> energy gate -> whisper.cpp wake check ("hey vini", fuzzy) -> whisper.cpp command -> intent rules
(local Ollama qwen3:8b fallback, output validated against a fixed action list) -> ADB to the TV -> spoken reply (macOS `say`).
TV volume is ducked on wake and restored after the command.

Commands: power on/off, open YouTube/Netflix/Prime/Hotstar/Spotify, search YouTube, volume up/down/set, mute/unmute, pause/play, home/back, help.

Plan, architecture and flow: `docs/Hey-Vini-Plan.pdf`. Setup steps: `docs/SETUP.md`.

## Quick start
```
bin/setup.sh            # brew deps, venv, whisper model (checksum), config.local.toml
bin/heyvini test        # unit tests
bin/heyvini doctor      # what is ready
bin/heyvini tv-connect  # after enabling debugging on the TV
bin/heyvini run --dry-run   # listen, print TV commands instead of sending them
bin/install-agent.sh    # launchd agent com.vol1.hey-vini
```
Swap the microphone: set `audio.input_device` in `config.local.toml` (`bin/heyvini devices` lists names).

Power-on from standby is not guaranteed (needs the TV's Wake-on-LAN/network standby), see the plan, section 4.

## Phone app (2026-12-15)
`src/heyvini/phone.py` + `src/heyvini/phone_web/` serve a hold-to-talk web app on 127.0.0.1:8326 (config `[phone]`), reached at https://vini.vedassync.in through the
Cloudflare tunnel behind Cloudflare Access (email one-time code, admins only; the server also verifies the Access token). The phone records 16 kHz audio, the Mac
understands it with the same Whisper models and runs the same Vini brain (TV, lights, Hindi, Claude chat); replies come back as text and the phone speaks them.
Registered as app `8326-vini-phone` (guide: `apps/8326-vini-phone/docs/`).

## Self-fix by voice (2026-12-16)
"Hey Vini, fix this" (or "that didn't work", "you got that wrong", "report a problem") saves the request and the last log lines to `state/fix-requests.md`,
then (config `[selffix] enabled`) runs Claude inside this folder only: it finds the cause in the 7-day log, fixes it, adds a test and runs all tests.
If they pass the fix is committed (`selffix: ...`) and Vini reloads itself; if it does not come back healthy within 90 s the fix is reverted and Vini reloads again.
Risky code, protected files and fewer tests are refused. Plan and limits: `docs/Vini-Self-Fix-Plan.pdf`. Revert by hand: `git revert <sha>`.

## Rest mode (2026-12-18)
"Shut up Vini", "good bye Vini", "Vini go offline", "Vini chup", "so jao" put Vini to rest: she still listens and logs everything but takes no actions and gives no answers.
"Activate Vini", "come back Vini", "good morning Vini", "welcome back Vini" wake her. The mode survives restarts (`state/rest.json`); the phone app still works.

## Device addresses
Devices are located by MAC address, so a router address change does not break Vini: the TV is re-found through the ARP table (plus a silent, rate-limited sweep of its own network) and WiZ bulbs by a getPilot rescan. The last known TV address is kept in `state/tv-host.txt`.

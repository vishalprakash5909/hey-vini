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

# Setup (Hey Vini)

## On the Mac
1. `bin/setup.sh` (installs whisper-cpp, portaudio, android-platform-tools via Homebrew; venv with Python 3.14; downloads and verifies `ggml-base.en.bin`).
2. Edit `config.local.toml` if the TV IP changes (`tv.host`), or the microphone (`audio.input_device`).
3. `bin/install-agent.sh`: first start shows a microphone prompt on the Mac screen: click **Allow**.

## On the TV (TCL C72K Google TV)
1. Settings > System > About > tap "Android TV OS build" 7 times (Developer options appear).
2. Settings > System > Developer options > **USB debugging** on, and **Network/Wireless debugging** if present.
3. Settings > System > Power/Network: enable **Wake on LAN / Wake on Wi-Fi / Network standby** if offered.
4. Mac: `bin/heyvini tv-connect`, then on the TV tick "Always allow from this computer" and press OK.

## Disable / revoke ADB
- TV: Developer options > turn **USB/Network debugging** off, or "Revoke USB debugging authorizations".
- Mac: `bin/heyvini tv-disconnect`; stop the agent with `launchctl bootout gui/$(id -u)/com.vol1.hey-vini`.

## Moving the drive to another Mac
Run `bin/setup.sh` there (recreates venv and dependencies), pair the microphone, run `bin/heyvini tv-connect` once.

## Phone app (optional, port 8326)
`[phone] enabled = true` in `config.local.toml` starts the phone server inside the agent (127.0.0.1:8326). The public side (Cloudflare Access app + tunnel route for
vini.vedassync.in) is described in `apps/8326-vini-phone/docs/SETUP.md`. Moving the drive: nothing extra on the Mac; Cloudflare keeps the route.

## Self-fix (optional)
`[selffix] enabled = true` in `config.local.toml` (needs `claude` logged in on the Mac, `bin/selftest.sh`, git in this folder). Vini reloads itself with
`launchctl kickstart -k gui/501/com.vol1.hey-vini` from `bin/selffix-finish.sh`; to let Claude sessions reload it too, add the allow rule
`Bash(launchctl kickstart -k gui/501/com.vol1.hey-vini)` under `permissions.allow` in `~/.claude/settings.json`. Off: `enabled = false`.

Hindi model: download `ggml-large-v3-turbo-q5_0.bin` (574 MB, whisper.cpp page on Hugging Face) into `models/` (git-ignored); without it Vini falls back to `ggml-small.bin`.

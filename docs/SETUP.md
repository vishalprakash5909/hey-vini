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

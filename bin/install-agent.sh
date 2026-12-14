#!/bin/bash
# Installs Hey Vini as a launchd agent (com.vol1.hey-vini). Run by Vi, not by Claude (like the other Mac services).
# First start asks for the microphone permission on the Mac screen: click Allow.
set -euo pipefail
APP="$(cd "$(dirname "$0")/.." && pwd)"
PLIST="$HOME/Library/LaunchAgents/com.vol1.hey-vini.plist"
mkdir -p "$HOME/Library/Logs/vol1" "$APP/../../logs/heartbeat"
[ -f "$APP/config.local.toml" ] || cp "$APP/config.example.toml" "$APP/config.local.toml"
cat > "$PLIST" <<EOP
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.vol1.hey-vini</string>
  <key>ProgramArguments</key><array><string>$APP/.venv/bin/python</string><string>-m</string><string>heyvini.main</string></array>
  <key>WorkingDirectory</key><string>$APP</string>
  <key>EnvironmentVariables</key><dict><key>PYTHONPATH</key><string>$APP/src</string><key>PATH</key><string>/opt/homebrew/bin:/usr/bin:/bin</string></dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>StandardOutPath</key><string>$HOME/Library/Logs/vol1/hey-vini.log</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/vol1/hey-vini.log</string>
</dict></plist>
EOP
launchctl bootout "gui/$(id -u)/com.vol1.hey-vini" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
sleep 3; tail -n 5 "$HOME/Library/Logs/vol1/hey-vini.log"
echo "Stop: launchctl bootout gui/$(id -u)/com.vol1.hey-vini"

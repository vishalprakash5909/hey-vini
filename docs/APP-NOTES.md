# What Vini can read in each TV app (learned live on the TCL C72K, 2026-12-15)

"Readable" = the TV's accessibility dump (`uiautomator`) exposes the app's text, so Vini can find buttons exactly.
"Picture only" = the dump has no text; only a screenshot (read by Claude) can show what is on screen, and a playing video is black.

| App | Readable? | Notes |
|---|---|---|
| Crunchyroll | yes | Search, results and the series page are readable. `play <title> on crunchyroll` works end to end. In the player, `select` shows controls but also PAUSES; "Next Episode" button was found but did not change the episode on S1E7. |
| Google TV launcher (Gemini tab) | yes | Used for `play <title>` without an app name. |
| Zee5 | yes (23 labels on its home) | Not logged in to anything paid here; not explored further yet. |
| Sun NXT | partly | Language picker on first launch. |
| Hotstar | no (38 nodes, no text) | Seek keys unreliable; `previous` media key restarts a video. |
| Netflix | no (6 nodes) | Picture only. |
| Prime Video | no (13 nodes) | Picture only; shows a profile picker first. |
| YouTube | no | Search works through a deep link. |
| Sony LIV, JioTV | logged out | "You have been logged out from this device". |
| Plex, Spotify, Apple TV, MX Player | not set up | Sign-in / loading screens. |

## Screenshots (adb screencap) per app
| App | Screenshot | Meaning |
|---|---|---|
| Netflix | blocked (0 bytes) | Neither the screen text nor the picture can be read. Only key presses and Google TV's title page work. Its `https://www.netflix.com/search?q=` deep link does NOT resolve on this TV. |
| Hotstar | blocked (0 bytes) | Same as Netflix. |
| Prime Video | tiny (~10 KB, blank) | Effectively blocked. |
| YouTube | works (1.4 MB) | Claude can read it; the TV text dump cannot. Search has its own deep link. |
| Zee5, Crunchyroll, Google TV | works | Crunchyroll/Zee5/Google TV also expose text, so Vini can drive them exactly. |

## What this means for series navigation (season / episode / next episode)
- Possible by voice today only where Vini can read the screen: Crunchyroll (search + series page proven; the player's Next Episode button did not respond on S1E7), Zee5 (readable, not yet probed with a series), YouTube (picture only).
- NOT possible by reading on Netflix, Hotstar and Prime Video: the TV blocks both the text and the picture. For them Vini can only press keys blindly. Google TV's title page ("play <title>") opens the app at the resume point, and moving between episodes then uses the remote-style commands ("select", "move down 2").

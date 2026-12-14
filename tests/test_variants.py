import pytest
from heyvini import intent as I

APPS = {"youtube": "x", "netflix": "y", "hotstar": "h"}

SEEK_TO = ["go to 30 min", "go at 30 min", "forward to 30 min", "forward to 30 minutes", "play from 30 min", "play from 30 minutes",
           "start from 30 minutes", "start at 30 minutes", "jump to 30 minutes", "skip to 30 minutes", "seek to 30 minutes",
           "move to 30 minutes", "take me to 30 minutes", "go to minute 30", "jump to the 30 minute mark", "fast forward to 30 minutes",
           "resume from 30 minutes", "continue from 30 minutes", "rewind to 30 minutes", "go back to 30 minutes", "at 30 minutes",
           "from 30 minutes", "go to thirty minutes", "wind to 30 minutes", "advance to 30 minutes", "play at 30 minutes"]
FWD = ["forward 30 min", "forward 30 minutes", "skip 30 minutes", "skip forward 30 minutes", "fast forward 30 minutes",
       "go forward 30 minutes", "move forward 30 minutes", "jump forward 30 minutes", "skip ahead 30 minutes", "go ahead 30 minutes",
       "advance 30 minutes", "forward by 30 minutes", "ahead 30 minutes"]
BACK = ["back 30 min", "rewind 30 minutes", "go back 30 minutes", "skip back 30 minutes", "move back 30 minutes", "backward 30 minutes",
        "jump back 30 minutes", "reverse 30 minutes", "rewind by 30 minutes", "go backward 30 minutes"]


@pytest.mark.parametrize("t", SEEK_TO)
def test_seek_to_variants(t):
    assert I.parse_rules(t, APPS) == {"action": "seek_to", "seconds": 1800}, t


@pytest.mark.parametrize("t", FWD)
def test_forward_variants(t):
    assert I.parse_rules(t, APPS) == {"action": "seek", "seconds": 1800}, t


@pytest.mark.parametrize("t", BACK)
def test_back_variants(t):
    assert I.parse_rules(t, APPS) == {"action": "seek", "seconds": -1800}, t


@pytest.mark.parametrize("t", ["from the beginning", "from beginning", "start over", "restart", "play from the start", "play again",
                               "go to the start", "go to the beginning", "start from the top"])
def test_restart_variants(t):
    assert I.parse_rules(t, APPS) == {"action": "restart"}, t


GROUPS = {
    "power_off": ["turn off", "turn off the tv", "turn the tv off", "switch off", "switch off the tv", "power off", "power off the tv",
                  "shut down", "shut down the tv", "tv off", "turn it off", "go to sleep", "put the tv to sleep", "sleep the tv", "sleep mode"],
    "power_on": ["turn on", "turn on the tv", "turn the tv on", "switch on", "switch on the tv", "power on", "wake up", "wake up the tv",
                 "wake the tv", "start the tv", "tv on", "turn it on"],
    "volume_up": ["volume up", "increase volume", "increase the volume", "raise the volume", "louder", "turn it up", "turn up the volume",
                  "up the volume", "make it louder", "volume higher", "more volume", "bump the volume", "volume increase"],
    "volume_down": ["volume down", "decrease volume", "decrease the volume", "lower the volume", "quieter", "turn it down",
                    "turn down the volume", "down the volume", "make it quieter", "softer", "less volume", "reduce volume", "volume lower"],
    "mute": ["mute", "mute the tv", "silence", "be quiet", "sound off", "no sound", "turn off the sound"],
    "unmute": ["unmute", "unmute the tv", "sound on", "bring back the sound", "turn the sound on", "restore the sound", "turn on the sound"],
    "pause": ["pause", "pause it", "pause the video", "stop", "stop it", "hold on", "wait", "freeze"],
    "play": ["play", "play it", "unpause", "continue", "start playing", "keep playing", "go on", "resume playing", "play the video"],
    "home": ["home", "go home", "go to home", "take me home", "home screen", "main screen", "go to the home screen", "back to home"],
    "back": ["back", "go back", "previous screen", "go to the previous screen", "return", "step back", "go one step back"],
    "select": ["ok", "okay", "select", "click", "choose", "choose this", "press ok", "press select", "confirm", "resume", "accept", "continue watching"],
}


@pytest.mark.parametrize("action,phrase", [(a, p) for a, ps in GROUPS.items() for p in ps])
def test_command_variants(action, phrase):
    got = I.parse_rules(phrase, APPS)
    assert got is not None and got["action"] == action, (phrase, got)
    got2 = I.parse_rules("Hey Vini, " + phrase, APPS)       # the wake phrase in front never changes the meaning
    assert got2 is not None and got2["action"] == action, ("hey vini " + phrase, got2)

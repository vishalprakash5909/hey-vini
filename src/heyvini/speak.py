import re
import subprocess

DEVANAGARI = re.compile(r"[\u0900-\u097F]")


def pick_voice(text, voice="", hindi_voice="Lekha"):
    """Hindi text (Devanagari) is read by the Hindi voice; everything else by the configured / default voice."""
    if hindi_voice and len(DEVANAGARI.findall(text)) >= 2:
        return hindi_voice
    return voice


def say(text, voice="", dry_run=False, log=print, hindi_voice="Lekha"):
    if dry_run:
        log("SAY " + text)
        return
    v = pick_voice(text, voice, hindi_voice)
    argv = ["/usr/bin/say"] + (["-v", v] if v else []) + ["--", text]
    subprocess.run(argv, check=False)

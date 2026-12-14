import subprocess


def say(text, voice="", dry_run=False, log=print):
    if dry_run:
        log("SAY " + text)
        return
    argv = ["/usr/bin/say"] + (["-v", voice] if voice else []) + ["--", text]
    subprocess.run(argv, check=False)

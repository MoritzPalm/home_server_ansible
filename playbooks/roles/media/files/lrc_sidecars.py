"""Write each track's beets lyrics next to the audio: synced as .lrc, plain as .txt (players read sidecars).

Run with beets' Python: /lsiopy/bin/python3 /config/lrc_sidecars.py [--selftest]
Runs after every import via the hook plugin. Only writes files whose content changed.
"""
import os
import re
import sys

SYNCED = re.compile(r"^\[\d+:\d\d(\.\d+)?\]", re.M)


def sidecar(path, lyrics):
    """-> (file to write, file to remove) for one track."""
    stem = os.path.splitext(path)[0]
    return (stem + ".lrc", stem + ".txt") if SYNCED.search(lyrics) else (stem + ".txt", stem + ".lrc")


def main():
    from beets import config
    from beets.library import Library

    config.read()
    written = 0
    for item in Library(config["library"].as_filename(), config["directory"].as_filename()).items("lyrics::."):
        path = item.path.decode("utf-8", "surrogateescape")
        target, other = sidecar(path, item.lyrics)
        text = "\n".join(item.lyrics.rstrip().splitlines()) + "\n"  # some sources use \r\n
        if os.path.exists(other):
            os.remove(other)
        if os.path.exists(target) and open(target, encoding="utf-8", errors="replace").read() == text:
            continue
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(text)
        written += 1
    print(f"lrc_sidecars: {written} written")


def selftest():
    assert sidecar("/m/a/01 X.flac", "[00:19.31] In times\n[00:23.25] b") == ("/m/a/01 X.lrc", "/m/a/01 X.txt")
    assert sidecar("/m/a/01 X.flac", "plain words\nmore") == ("/m/a/01 X.txt", "/m/a/01 X.lrc")


if __name__ == "__main__":
    selftest()
    if "--selftest" not in sys.argv:
        main()

#!/bin/sh
# badfiles checker for FLAC: decodes cleanly (flac -st), and was not transcoded from MP3 (fakeflac.py).
flac -st "$1" && python3 /config/fakeflac.py "$1"

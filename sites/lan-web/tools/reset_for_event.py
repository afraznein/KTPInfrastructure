#!/usr/bin/env python3
"""Retired. It used to wipe the event tables for the next event, and the
archive's demos, photos and award ballots with them.

Every event table now carries its edition, so the next event starts by
setting LAN_EDITION: its schedule, bracket, polls and publish switches start
empty and closed, and earlier editions keep their rows. Nothing needs wiping.

This file stays, as a refusal, so the next deploy replaces the old copy on the
server rather than leaving it there to be run.
"""
import sys

REFUSAL = (
    "tools/reset_for_event.py is retired and does nothing.\n"
    "Every event table is scoped to its edition, so the next event starts by setting\n"
    "LAN_EDITION and restarting lan-web; earlier editions' schedule, bracket, demos,\n"
    "photos and awards stay where they are. No table or upload was touched.\n"
)


def main() -> int:
    sys.stderr.write(REFUSAL)
    return 2


if __name__ == "__main__":
    sys.exit(main())

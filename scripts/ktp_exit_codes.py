"""The exit-code standard every fleet audit/check script follows.

    0  OK              looked at everything it was asked to; nothing to report
    1  FINDING         looked, and found something (drift, a stale row, a red check)
    2  COULD_NOT_LOOK  no verdict: did not run, unreachable, partial coverage,
                       bad usage or config, a crash

COULD_NOT_LOOK outranks FINDING. A sweep that missed a host has an incomplete
finding list, and a caller told only "1" would act on it as if it were whole.

A script may add codes of 3 and above for a named reason it could not look.
Callers treat every code they do not know as COULD_NOT_LOOK, never as a pass.

Full table, the callers and the one documented exception: scripts/README.md,
section "Exit codes".
"""
from __future__ import annotations

import sys
import traceback

OK = 0
FINDING = 1
COULD_NOT_LOOK = 2


def verdict(found, could_not_look=False):
    """The code for one run: could-not-look first, then finding, then OK."""
    if could_not_look:
        return COULD_NOT_LOOK
    return FINDING if found else OK


def interpret(code):
    """What a child's exit status means to a caller that knows only the standard."""
    if code == OK:
        return OK
    if code == FINDING:
        return FINDING
    return COULD_NOT_LOOK


def run(main):
    """Run main() and exit with its code, mapping every non-verdict to COULD_NOT_LOOK.

    Python exits 1 on an uncaught exception and on sys.exit("message"), which
    is FINDING here. Neither looked, so neither may report one. A main() that
    falls off its end returns None, which is also not a verdict.
    """
    try:
        code = main()
    except SystemExit as exc:
        if exc.code is None:
            code = OK
        elif isinstance(exc.code, int):
            code = exc.code
        else:
            print(exc.code, file=sys.stderr)
            code = COULD_NOT_LOOK
    except KeyboardInterrupt:
        code = COULD_NOT_LOOK
    except Exception:
        traceback.print_exc()
        code = COULD_NOT_LOOK
    if not isinstance(code, int) or isinstance(code, bool):
        print("%s returned %r, which is not an exit code" % (main.__name__, code),
              file=sys.stderr)
        code = COULD_NOT_LOOK
    sys.exit(code)

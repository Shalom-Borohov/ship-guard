import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from guard.commands import run
from guard.messages import UNREADABLE_PULL_REQUEST
from guard.pull_request import read_facts
from guard.rules import hold_reasons

HOLD_EXIT_CODE = 1


def guard(run_command, repo, number, noreply_email):
    try:
        facts = read_facts(run_command, repo, number)
    except Exception:
        return None, [UNREADABLE_PULL_REQUEST]

    return facts, hold_reasons(facts, noreply_email)


def main(environment):
    _facts, reasons = guard(run, environment["GH_REPO"], int(environment["PR_NUMBER"]), environment["NOREPLY_EMAIL"])

    for reason in reasons:
        print(reason)

    return HOLD_EXIT_CODE if reasons else 0


if __name__ == "__main__":
    sys.exit(main(os.environ))

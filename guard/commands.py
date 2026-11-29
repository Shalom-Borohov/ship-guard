import subprocess

COMMAND_TIMEOUT_SECONDS = 120
STEP_WORDS = 3


class CommandFailed(Exception):
    def __init__(self, step, output):
        super().__init__(step)
        self.step = step
        self.output = output


class CommandTimedOut(CommandFailed):
    pass


def run(arguments, timeout=COMMAND_TIMEOUT_SECONDS):
    step = " ".join(arguments[:STEP_WORDS])

    try:
        completed = subprocess.run(arguments, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as timed_out:
        raise CommandTimedOut(step, str(timed_out)) from timed_out

    if completed.returncode != 0:
        raise CommandFailed(step, completed.stderr)

    return completed.stdout.strip()

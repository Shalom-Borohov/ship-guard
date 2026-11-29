import json

from guard.commands import CommandFailed

REPO = "owner/app"
PULL_NUMBER = 7
HEAD_SHA = "a1b2c3"
NOREPLY_EMAIL = "1+owner@users.noreply.github.com"
NOT_FOUND = CommandFailed("gh api", "gh: Not Found (HTTP 404)")


class FakeGitHub:
    def __init__(self, answers):
        self.answers = dict(answers)
        self.calls = []
        self.timeouts = {}

    def __call__(self, arguments, timeout=None):
        command = " ".join(arguments)
        self.calls.append(command)
        self.timeouts[command] = timeout
        prefixes = [prefix for prefix in self.answers if command.startswith(prefix)]

        if not prefixes:
            return ""

        answer = self.answers[max(prefixes, key=len)]

        if isinstance(answer, list):
            answer = answer.pop(0) if len(answer) > 1 else answer[0]

        if isinstance(answer, Exception):
            raise answer

        return answer

    def calls_starting(self, prefix):
        return [call for call in self.calls if call.startswith(prefix)]


def pull_json(draft=False, body="Keeps the month on screen.\n\nCloses #12", branch="claude/issue-12", head_sha=HEAD_SHA):
    return json.dumps({"draft": draft, "body": body, "head": {"ref": branch, "sha": head_sha}, "base": {"ref": "main"}})


def clean_pull_request_answers():
    endpoint = f"gh api repos/{REPO}/pulls/{PULL_NUMBER}"

    return {
        endpoint: pull_json(),
        f"{endpoint}/files": json.dumps([[{"filename": "src/app.js"}]]),
        f"{endpoint}/commits": json.dumps([[{"commit": {"author": {"email": NOREPLY_EMAIL}}}]]),
        f"gh api repos/{REPO}/compare/main...{HEAD_SHA}": json.dumps({"behind_by": 0}),
    }

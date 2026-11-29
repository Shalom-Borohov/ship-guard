import json
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from guard.commands import COMMAND_TIMEOUT_SECONDS, CommandFailed, CommandTimedOut, run
from guard.main import guard
from guard.messages import DRAFT
from guard.pull_request import read_pull
from guard.rules import issue_number
from ship import messages

DEFAULT_DEPLOY_WORKFLOW = "deploy.yml"
DEFAULT_BASE_BRANCH = "main"
NEEDS_YOU_LABEL = "needs-you"
REQUIRED_CHECKS_RULE = "required_status_checks"
COMPLETED_REASON = "completed"
DISPATCH_EVENT = "workflow_dispatch"
SECONDS_PER_MINUTE = 60
CHECKS_REGISTER_MINUTES = 5
CHECKS_MINUTES = 30
DEPLOY_APPEAR_MINUTES = 2
DEPLOY_MINUTES = 15
POLL_INTERVAL_SECONDS = 10


class NewerRunOwnsIt(Exception):
    pass


@dataclass(frozen=True)
class Job:
    run: Callable
    sleep: Callable
    now: Callable
    repo: str
    pull_number: int
    head_sha: str
    noreply_email: str
    deploy_workflow: str
    base_branch: str


def job_from(environment, run_command, sleep, now):
    return Job(
        run_command, sleep, now, environment["GH_REPO"], int(environment["PR_NUMBER"]), environment["HEAD_SHA"], environment["NOREPLY_EMAIL"],
        environment.get("DEPLOY_WORKFLOW", DEFAULT_DEPLOY_WORKFLOW), environment.get("BASE_BRANCH", DEFAULT_BASE_BRANCH),
    )


def gh(job, *arguments, timeout=COMMAND_TIMEOUT_SECONDS):
    return job.run(["gh", *arguments, "-R", job.repo], timeout=timeout)


def api(job, *arguments):
    return job.run(["gh", "api", *arguments])


def hold(job, target, reasons):
    api(job, f"repos/{job.repo}/issues/{target}/comments", "-f", f"body={messages.held(job.pull_number, reasons)}")
    api(job, f"repos/{job.repo}/issues/{target}/labels", "-f", f"labels[]={NEEDS_YOU_LABEL}")


def poll(job, minutes, attempt):
    deadline = job.now() + timedelta(minutes=minutes)

    while True:
        found = attempt()

        if found or job.now() >= deadline:
            return found

        job.sleep(POLL_INTERVAL_SECONDS)


def required_contexts(job):
    rules = json.loads(api(job, f"repos/{job.repo}/rules/branches/{job.base_branch}"))

    return {
        check["context"]
        for rule in rules if rule["type"] == REQUIRED_CHECKS_RULE
        for check in rule["parameters"]["required_status_checks"]
    }


def registered_checks(job):
    try:
        return {check["name"] for check in json.loads(gh(job, "pr", "checks", str(job.pull_number), "--required", "--json", "name"))}
    except CommandFailed:
        return set()


def checks_reasons(job):
    expected = required_contexts(job)

    if not expected:
        return [messages.no_required_checks(job.base_branch)]

    if not poll(job, CHECKS_REGISTER_MINUTES, lambda: expected <= registered_checks(job)):
        return [messages.checks_never_registered(CHECKS_REGISTER_MINUTES)]

    try:
        gh(job, "pr", "checks", str(job.pull_number), "--required", "--watch", "--fail-fast", timeout=CHECKS_MINUTES * SECONDS_PER_MINUTE)
    except CommandTimedOut:
        return [messages.checks_timed_out(CHECKS_MINUTES)]
    except CommandFailed:
        return [messages.CHECKS_FAILED]

    return []


def merge_reasons(job):
    reasons = checks_reasons(job)

    if reasons:
        return reasons

    pull = read_pull(job.run, job.repo, job.pull_number)

    if pull["draft"]:
        return [DRAFT]

    if pull["head"]["sha"] != job.head_sha:
        raise NewerRunOwnsIt

    gh(job, "pr", "merge", str(job.pull_number), "--squash", "--match-head-commit", job.head_sha)

    return []


def dispatched_run(job, started):
    try:
        runs = json.loads(gh(
            job, "run", "list", "--workflow", job.deploy_workflow, "--event", DISPATCH_EVENT, "--limit", "1", "--json", "databaseId,createdAt,url",
        ))
    except CommandFailed:
        return None

    return next((deploy_run for deploy_run in runs if datetime.fromisoformat(deploy_run["createdAt"]) >= started), None)


def deploy(job):
    started = job.now().replace(microsecond=0)

    try:
        gh(job, "workflow", "run", job.deploy_workflow, "--ref", job.base_branch)
    except CommandFailed:
        return messages.DEPLOY_NOT_STARTED

    deploy_run = poll(job, DEPLOY_APPEAR_MINUTES, lambda: dispatched_run(job, started))

    if not deploy_run:
        return messages.DEPLOY_NOT_STARTED

    try:
        gh(job, "run", "watch", str(deploy_run["databaseId"]), "--exit-status", timeout=DEPLOY_MINUTES * SECONDS_PER_MINUTE)
    except CommandTimedOut:
        return messages.deploy_timed_out(DEPLOY_MINUTES, deploy_run["url"])
    except CommandFailed:
        return messages.deploy_failed(deploy_run["url"])

    return messages.deployed(deploy_run["url"])


def finish_merged(job, branch, issue):
    try:
        api(job, "-X", "DELETE", f"repos/{job.repo}/git/refs/heads/{branch}")
    except CommandFailed:
        pass

    notes = []

    try:
        gh(job, "issue", "close", str(issue), "--reason", COMPLETED_REASON)
    except CommandFailed:
        notes.append(messages.issue_not_closed(issue))

    try:
        deploy_outcome = deploy(job)
    except Exception:
        deploy_outcome = messages.DEPLOY_UNKNOWN

    comment = messages.merged(job.pull_number, job.base_branch, deploy_outcome, notes)
    api(job, f"repos/{job.repo}/issues/{issue}/comments", "-f", f"body={comment}")


def ship(job):
    facts, reasons = guard(job.run, job.repo, job.pull_number, job.noreply_email)
    issue = issue_number(facts.head_branch) if facts else None

    if reasons:
        hold(job, issue or job.pull_number, reasons)

        return

    try:
        reasons = merge_reasons(job)
    except NewerRunOwnsIt:
        return
    except CommandFailed as failure:
        reasons = [messages.step_failed(failure.step)]

    if reasons:
        hold(job, issue, reasons)
    else:
        finish_merged(job, facts.head_branch, issue)


def utc_now():
    return datetime.now(timezone.utc)


if __name__ == "__main__":
    ship(job_from(os.environ, run, time.sleep, utc_now))

import json
import unittest
from datetime import datetime, timedelta, timezone

from guard.commands import CommandFailed, CommandTimedOut
from ship.ship import job_from, ship
from test.unit.fake_github import HEAD_SHA, NOREPLY_EMAIL, PULL_NUMBER, REPO, FakeGitHub, clean_pull_request_answers, pull_json

PULL_ENDPOINT = f"gh api repos/{REPO}/pulls/{PULL_NUMBER}"
ISSUE_COMMENTS = f"gh api repos/{REPO}/issues/12/comments"
PULL_COMMENTS = f"gh api repos/{REPO}/issues/{PULL_NUMBER}/comments"
RUN_URL = "https://github.com/owner/app/actions/runs/99"
OLD_RUN = json.dumps([{"databaseId": 98, "createdAt": "2026-11-29T09:00:00Z", "url": "https://github.com/owner/app/actions/runs/98"}])
NEW_RUN = json.dumps([{"databaseId": 99, "createdAt": "2026-11-29T10:00:00Z", "url": RUN_URL}])
REQUIRED_CHECK_RULES = json.dumps([
    {"type": "deletion"},
    {"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "check"}, {"context": "e2e"}]}},
])
ENVIRONMENT = {"GH_REPO": REPO, "PR_NUMBER": str(PULL_NUMBER), "HEAD_SHA": HEAD_SHA, "NOREPLY_EMAIL": NOREPLY_EMAIL}


class FakeClock:
    def __init__(self):
        self.current = datetime(2026, 11, 29, 10, 0, 0, 400_000, tzinfo=timezone.utc)

    def now(self):
        return self.current

    def sleep(self, seconds):
        self.current += timedelta(seconds=seconds)


class ShipTest(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.fake = FakeGitHub({
            **clean_pull_request_answers(),
            f"gh api repos/{REPO}/rules/branches/main": REQUIRED_CHECK_RULES,
            f"gh pr checks {PULL_NUMBER} --required --json name": json.dumps([{"name": "check"}, {"name": "e2e"}]),
            "gh run list": NEW_RUN,
        })

    def ship(self, **environment):
        ship(job_from({**ENVIRONMENT, **environment}, self.fake, self.clock.sleep, self.clock.now))

    def comments(self, prefix=ISSUE_COMMENTS):
        return self.fake.calls_starting(prefix)

    def assert_held(self, reason, prefix=ISSUE_COMMENTS, target=12):
        self.assertEqual(self.fake.calls_starting("gh pr merge"), [])
        self.assert_held_after_any_merge(reason, prefix, target)

    def assert_held_after_any_merge(self, reason, prefix=ISSUE_COMMENTS, target=12):
        self.assertEqual(len(self.comments(prefix)), 1)
        self.assertIn(f"body=<!-- claude-ship -->\nה-PR #{PULL_NUMBER} נשאר פתוח:\n", self.comments(prefix)[0])
        self.assertIn(f"- {reason}", self.comments(prefix)[0])
        self.assertEqual(self.fake.calls_starting(f"gh api repos/{REPO}/issues/{target}/labels"), [f"gh api repos/{REPO}/issues/{target}/labels -f labels[]=needs-you"])

    def test_a_clean_pull_request_is_merged_closed_deployed_and_reported(self):
        self.ship()

        gh_commands = [call for call in self.fake.calls if not call.startswith("gh api")]
        self.assertTrue(all(call.endswith(f"-R {REPO}") for call in gh_commands))
        self.assertEqual(self.fake.calls_starting("gh pr merge"), [f"gh pr merge {PULL_NUMBER} --squash --match-head-commit {HEAD_SHA} -R {REPO}"])
        self.assertIn(f"gh api -X DELETE repos/{REPO}/git/refs/heads/claude/issue-12", self.fake.calls)
        self.assertEqual(self.fake.calls_starting("gh issue close"), [f"gh issue close 12 --reason completed -R {REPO}"])
        self.assertEqual(self.fake.calls_starting("gh workflow run"), [f"gh workflow run deploy.yml --ref main -R {REPO}"])
        self.assertEqual(
            self.fake.calls_starting("gh run list"),
            [f"gh run list --workflow deploy.yml --event workflow_dispatch --limit 1 --json databaseId,createdAt,url -R {REPO}"],
        )
        self.assertEqual(self.fake.calls_starting("gh run watch"), [f"gh run watch 99 --exit-status -R {REPO}"])
        self.assertEqual(self.comments(), [f"{ISSUE_COMMENTS} -f body=<!-- claude-ship -->\nה-PR #7 מוזג ל-main. ה-deploy עבר: {RUN_URL}"])
        self.assertEqual(self.fake.calls_starting(f"gh api repos/{REPO}/issues/12/labels"), [])

    def test_the_deploy_workflow_and_base_branch_come_from_the_environment(self):
        self.fake.answers[f"gh api repos/{REPO}/rules/branches/release"] = REQUIRED_CHECK_RULES

        self.ship(DEPLOY_WORKFLOW="pages.yml", BASE_BRANCH="release")

        self.assertEqual(self.fake.calls_starting("gh workflow run"), [f"gh workflow run pages.yml --ref release -R {REPO}"])
        self.assertIn("מוזג ל-release", self.comments()[0])

    def test_a_guard_reason_holds_with_a_comment_and_a_label_on_the_issue(self):
        self.fake.answers[f"{PULL_ENDPOINT}/commits"] = json.dumps([[{"commit": {"author": {"email": "someone@example.com"}}}]])

        self.ship()

        self.assert_held("יש commit שה-author email שלו הוא לא ה-noreply")
        self.assertEqual(self.fake.calls_starting("gh pr checks"), [])

    def test_a_branch_without_an_issue_number_is_held_on_the_pull_request(self):
        self.fake.answers[PULL_ENDPOINT] = pull_json(branch="feature/month")

        self.ship()

        self.assert_held("שם ה-branch הוא feature/month, לא claude/issue-<מספר>", PULL_COMMENTS, PULL_NUMBER)

    def test_a_guard_error_holds_on_the_pull_request(self):
        self.fake.answers[PULL_ENDPOINT] = CommandFailed("gh api", "gh: Bad credentials (HTTP 401)")

        self.ship()

        self.assert_held("לא הצלחתי לקרוא את ה-PR", PULL_COMMENTS, PULL_NUMBER)

    def test_a_base_without_required_checks_holds(self):
        self.fake.answers[f"gh api repos/{REPO}/rules/branches/main"] = json.dumps([{"type": "deletion"}])

        self.ship()

        self.assert_held("ל-main אין required checks, ואני ממזג רק כשהם עוברים")

    def test_checks_that_never_register_hold_after_five_minutes(self):
        started = self.clock.now()
        self.fake.answers[f"gh pr checks {PULL_NUMBER} --required --json name"] = [
            CommandFailed("gh pr checks", "no required checks reported"),
            json.dumps([{"name": "check"}]),
        ]

        self.ship()

        self.assert_held("ה-required checks לא הופיעו על ה-PR בתוך 5 דקות")
        self.assertGreaterEqual(self.clock.now() - started, timedelta(minutes=5))
        self.assertLess(self.clock.now() - started, timedelta(minutes=6))

    def test_checks_that_register_late_are_waited_for(self):
        self.fake.answers[f"gh pr checks {PULL_NUMBER} --required --json name"] = [
            CommandFailed("gh pr checks", "no required checks reported"),
            json.dumps([{"name": "check"}]),
            json.dumps([{"name": "check"}, {"name": "e2e"}]),
        ]

        self.ship()

        self.assertEqual(len(self.fake.calls_starting("gh pr merge")), 1)

    def test_failing_checks_hold(self):
        self.fake.answers[f"gh pr checks {PULL_NUMBER} --required --watch"] = CommandFailed("gh pr checks", "")

        self.ship()

        self.assert_held("ה-CI נכשל")

    def test_checks_that_run_past_thirty_minutes_hold(self):
        watch = f"gh pr checks {PULL_NUMBER} --required --watch --fail-fast -R {REPO}"
        self.fake.answers[watch] = CommandTimedOut("gh pr checks", "")

        self.ship()

        self.assert_held("ה-CI לא הסתיים בתוך 30 דקות")
        self.assertEqual(self.fake.timeouts[watch], 30 * 60)

    def test_a_head_that_moved_before_the_merge_stops_quietly(self):
        self.fake.answers[PULL_ENDPOINT] = [pull_json(), pull_json(head_sha="d4e5f6")]

        self.ship()

        self.assertEqual(self.fake.calls_starting("gh pr merge"), [])
        self.assertEqual(self.comments(), [])

    def test_a_draft_at_the_second_read_holds(self):
        self.fake.answers[PULL_ENDPOINT] = [pull_json(), pull_json(draft=True)]

        self.ship()

        self.assert_held("ה-PR עדיין draft")

    def test_a_failed_merge_holds(self):
        self.fake.answers["gh pr merge"] = CommandFailed("gh pr merge", "Head branch was modified")

        self.ship()

        self.assert_held_after_any_merge("gh pr merge נכשל")
        self.assertEqual(self.fake.calls_starting("gh issue close"), [])
        self.assertEqual(self.fake.calls_starting("gh workflow run"), [])

    def test_a_failed_branch_delete_is_ignored(self):
        self.fake.answers["gh api -X DELETE"] = CommandFailed("gh api", "Reference does not exist")

        self.ship()

        self.assertEqual(len(self.fake.calls_starting("gh issue close")), 1)
        self.assertIn("ה-deploy עבר", self.comments()[0])

    def test_an_issue_that_would_not_close_is_reported(self):
        self.fake.answers["gh issue close"] = CommandFailed("gh issue close", "")

        self.ship()

        self.assertEqual(self.comments(), [
            f"{ISSUE_COMMENTS} -f body=<!-- claude-ship -->\nה-PR #7 מוזג ל-main. ה-deploy עבר: {RUN_URL}\nלא הצלחתי לסגור את #12, צריך לסגור ידנית",
        ])

    def test_a_failed_deploy_is_reported_with_its_run(self):
        self.fake.answers["gh run watch"] = CommandFailed("gh run watch", "")

        self.ship()

        self.assertEqual(self.comments(), [f"{ISSUE_COMMENTS} -f body=<!-- claude-ship -->\nה-PR #7 מוזג ל-main. ה-deploy נכשל: {RUN_URL}"])

    def test_a_deploy_past_fifteen_minutes_is_reported_with_its_run(self):
        self.fake.answers["gh run watch"] = CommandTimedOut("gh run watch", "")

        self.ship()

        self.assertIn(f"ה-deploy לא הסתיים בתוך 15 דקות: {RUN_URL}", self.comments()[0])
        self.assertEqual(self.fake.timeouts[f"gh run watch 99 --exit-status -R {REPO}"], 15 * 60)

    def test_a_deploy_run_that_appears_late_is_watched(self):
        self.fake.answers["gh run list"] = [OLD_RUN, "[]", NEW_RUN]

        self.ship()

        self.assertEqual(self.fake.calls_starting("gh run watch"), [f"gh run watch 99 --exit-status -R {REPO}"])

    def test_a_deploy_that_never_appears_is_reported(self):
        self.fake.answers["gh run list"] = OLD_RUN

        self.ship()

        self.assertEqual(self.fake.calls_starting("gh run watch"), [])
        self.assertEqual(self.comments(), [f"{ISSUE_COMMENTS} -f body=<!-- claude-ship -->\nה-PR #7 מוזג ל-main. ה-deploy לא התחיל"])

    def test_a_deploy_that_cannot_be_started_is_reported(self):
        self.fake.answers["gh workflow run"] = CommandFailed("gh workflow run", "")

        self.ship()

        self.assertIn("ה-deploy לא התחיל", self.comments()[0])

    def test_an_unexpected_error_after_the_merge_still_comments(self):
        self.fake.answers["gh run list"] = "not json"

        self.ship()

        self.assertEqual(self.comments(), [f"{ISSUE_COMMENTS} -f body=<!-- claude-ship -->\nה-PR #7 מוזג ל-main. מצב ה-deploy לא ידוע"])


if __name__ == "__main__":
    unittest.main()

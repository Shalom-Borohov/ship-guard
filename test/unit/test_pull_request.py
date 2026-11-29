import contextlib
import io
import json
import sys
import unittest
from unittest import mock

from guard.commands import CommandFailed, CommandTimedOut, run
from guard.main import guard, main
from guard.pull_request import read_facts
from test.unit.fake_github import HEAD_SHA, NOREPLY_EMAIL, NOT_FOUND, PULL_NUMBER, REPO, FakeGitHub, clean_pull_request_answers, pull_json

PULL_ENDPOINT = f"gh api repos/{REPO}/pulls/{PULL_NUMBER}"
BASE_PACKAGE = '{"name": "app", "version": "1.0.0"}'
BUMPED_PACKAGE = '{"name": "app", "version": "1.0.1"}'


def fake_with(**answers):
    return FakeGitHub({**clean_pull_request_answers(), **{answers_key(name): answer for name, answer in answers.items()}})


def answers_key(name):
    return {
        "pull": PULL_ENDPOINT,
        "files": f"{PULL_ENDPOINT}/files",
        "commits": f"{PULL_ENDPOINT}/commits",
        "compare": f"gh api repos/{REPO}/compare/main...{HEAD_SHA}",
    }[name]


class ReadFactsTest(unittest.TestCase):
    def test_reads_the_facts_of_a_pull_request(self):
        facts = read_facts(fake_with(), REPO, PULL_NUMBER)

        self.assertFalse(facts.is_draft)
        self.assertEqual(facts.body, "Keeps the month on screen.\n\nCloses #12")
        self.assertEqual(facts.head_branch, "claude/issue-12")
        self.assertEqual(facts.author_emails, (NOREPLY_EMAIL,))
        self.assertEqual(facts.changed_paths, ("src/app.js",))
        self.assertEqual(facts.behind_by, 0)
        self.assertEqual(facts.package_texts, {})

    def test_an_empty_body_reads_as_empty_text(self):
        facts = read_facts(fake_with(pull=json.dumps({**json.loads(pull_json()), "body": None})), REPO, PULL_NUMBER)

        self.assertEqual(facts.body, "")

    def test_reads_every_page_of_files_and_commits(self):
        files = [[{"filename": "src/a.js"}, {"filename": "src/b.js"}], [{"filename": "src/c.js"}]]
        commits = [[{"commit": {"author": {"email": "first@example.com"}}}], [{"commit": {"author": {"email": "second@example.com"}}}]]
        fake = fake_with(files=json.dumps(files), commits=json.dumps(commits))

        facts = read_facts(fake, REPO, PULL_NUMBER)

        self.assertEqual(facts.changed_paths, ("src/a.js", "src/b.js", "src/c.js"))
        self.assertEqual(facts.author_emails, ("first@example.com", "second@example.com"))
        self.assertEqual(fake.calls_starting(f"{PULL_ENDPOINT}/files"), [f"{PULL_ENDPOINT}/files --paginate --slurp"])
        self.assertEqual(fake.calls_starting(f"{PULL_ENDPOINT}/commits"), [f"{PULL_ENDPOINT}/commits --paginate --slurp"])

    def test_a_renamed_file_lists_its_previous_path(self):
        files = [[{"filename": "src/index.ts", "previous_filename": "worker/index.ts"}]]

        self.assertEqual(read_facts(fake_with(files=json.dumps(files)), REPO, PULL_NUMBER).changed_paths, ("src/index.ts", "worker/index.ts"))

    def test_reads_how_far_behind_the_base_the_branch_is(self):
        self.assertEqual(read_facts(fake_with(compare=json.dumps({"behind_by": 3})), REPO, PULL_NUMBER).behind_by, 3)

    def test_reads_each_package_file_at_the_base_and_the_head(self):
        fake = fake_with(files=json.dumps([[{"filename": "app/package.json"}, {"filename": "package-lock.json"}]]))
        contents = f"gh api repos/{REPO}/contents"
        fake.answers[f"{contents}/app/package.json?ref=main"] = BASE_PACKAGE
        fake.answers[f"{contents}/app/package.json?ref={HEAD_SHA}"] = BUMPED_PACKAGE
        fake.answers[f"{contents}/package-lock.json?ref=main"] = NOT_FOUND
        fake.answers[f"{contents}/package-lock.json?ref={HEAD_SHA}"] = BASE_PACKAGE

        facts = read_facts(fake, REPO, PULL_NUMBER)

        self.assertEqual(facts.package_texts, {"app/package.json": (BASE_PACKAGE, BUMPED_PACKAGE), "package-lock.json": (None, BASE_PACKAGE)})
        self.assertIn(f"{contents}/app/package.json?ref=main -H Accept: application/vnd.github.raw+json", fake.calls)

    def test_a_failure_other_than_not_found_is_not_a_missing_file(self):
        fake = fake_with(files=json.dumps([[{"filename": "package.json"}]]))
        fake.answers[f"gh api repos/{REPO}/contents/package.json"] = CommandFailed("gh api", "gh: Server Error (HTTP 500)")

        with self.assertRaises(CommandFailed):
            read_facts(fake, REPO, PULL_NUMBER)


class GuardTest(unittest.TestCase):
    def test_a_clean_pull_request_has_no_reasons(self):
        facts, reasons = guard(fake_with(), REPO, PULL_NUMBER, NOREPLY_EMAIL)

        self.assertEqual(facts.head_branch, "claude/issue-12")
        self.assertEqual(reasons, [])

    def test_the_rules_decide_the_reasons(self):
        _facts, reasons = guard(fake_with(pull=pull_json(draft=True)), REPO, PULL_NUMBER, NOREPLY_EMAIL)

        self.assertEqual(reasons, ["ה-PR עדיין draft"])

    def test_an_error_while_reading_holds(self):
        for answers in [{"pull": CommandFailed("gh api", "gh: Bad credentials (HTTP 401)")}, {"compare": "not json"}, {"files": json.dumps([[{}]])}]:
            with self.subTest(answers=answers):
                facts, reasons = guard(fake_with(**answers), REPO, PULL_NUMBER, NOREPLY_EMAIL)

                self.assertIsNone(facts)
                self.assertEqual(reasons, ["לא הצלחתי לקרוא את ה-PR"])


class MainTest(unittest.TestCase):
    def exit_code_and_output(self, fake):
        printed = io.StringIO()
        environment = {"GH_REPO": REPO, "PR_NUMBER": str(PULL_NUMBER), "NOREPLY_EMAIL": NOREPLY_EMAIL}

        with mock.patch("guard.main.run", fake), contextlib.redirect_stdout(printed):
            exit_code = main(environment)

        return exit_code, printed.getvalue()

    def test_prints_one_reason_per_line_and_exits_1(self):
        exit_code, output = self.exit_code_and_output(fake_with(pull=pull_json(draft=True, body="")))

        self.assertEqual(exit_code, 1)
        self.assertEqual(output, "ה-PR עדיין draft\nבתיאור ה-PR אין Closes #12\n")

    def test_exits_0_with_nothing_printed_when_the_pull_request_may_merge(self):
        self.assertEqual(self.exit_code_and_output(fake_with()), (0, ""))


class RunTest(unittest.TestCase):
    def test_returns_the_output(self):
        self.assertEqual(run([sys.executable, "-c", "print('done')"]), "done")

    def test_a_non_zero_exit_raises_with_the_error_output(self):
        with self.assertRaises(CommandFailed) as raised:
            run([sys.executable, "-c", "import sys; sys.stderr.write('gh: Not Found (HTTP 404)'); sys.exit(1)"])

        self.assertIn("HTTP 404", raised.exception.output)

    def test_a_command_that_runs_too_long_times_out(self):
        with self.assertRaises(CommandTimedOut):
            run([sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.2)


if __name__ == "__main__":
    unittest.main()

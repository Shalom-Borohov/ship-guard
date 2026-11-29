DRAFT = "ה-PR עדיין draft"
WRONG_AUTHOR_EMAIL = "יש commit שה-author email שלו הוא לא ה-noreply"
BEHIND_BASE = "ה-branch מאחורי ה-base"
UNREADABLE_PULL_REQUEST = "לא הצלחתי לקרוא את ה-PR"


def wrong_branch(branch):
    return f"שם ה-branch הוא {branch}, לא claude/issue-<מספר>"


def missing_closing_reference(issue):
    return f"בתיאור ה-PR אין Closes #{issue}"


def guarded_path(path):
    return f"נוגע ב-{path}"


def secrets_found(paths):
    return f"יש קובצי סודות: {', '.join(paths)}"

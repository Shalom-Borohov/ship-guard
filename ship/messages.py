MARKER = "<!-- claude-ship -->"
CHECKS_FAILED = "ה-CI נכשל"
DEPLOY_NOT_STARTED = "ה-deploy לא התחיל"
DEPLOY_UNKNOWN = "מצב ה-deploy לא ידוע"


def step_failed(step):
    return f"{step} נכשל"


def no_required_checks(base):
    return f"ל-{base} אין required checks, ואני ממזג רק כשהם עוברים"


def checks_never_registered(minutes):
    return f"ה-required checks לא הופיעו על ה-PR בתוך {minutes} דקות"


def checks_timed_out(minutes):
    return f"ה-CI לא הסתיים בתוך {minutes} דקות"


def deployed(run_url):
    return f"ה-deploy עבר: {run_url}"


def deploy_failed(run_url):
    return f"ה-deploy נכשל: {run_url}"


def deploy_timed_out(minutes, run_url):
    return f"ה-deploy לא הסתיים בתוך {minutes} דקות: {run_url}"


def issue_not_closed(issue):
    return f"לא הצלחתי לסגור את #{issue}, צריך לסגור ידנית"


def held(pull_number, reasons):
    return "\n".join([MARKER, f"ה-PR #{pull_number} נשאר פתוח:", *(f"- {reason}" for reason in reasons)])


def merged(pull_number, base, deploy_outcome, notes):
    return "\n".join([MARKER, f"ה-PR #{pull_number} מוזג ל-{base}. {deploy_outcome}", *notes])

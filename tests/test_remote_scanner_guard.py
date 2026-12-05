"""DECISION-06: TFLint/Trivy no runner somente no escopo aprovado; qualquer desvio é BLOCKED (fail-closed)."""

import copy
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import remote_scanner_guard as guard

RECORD: dict[str, Any] = json.loads(guard.RECORD.read_text())
NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
TOOLS = {
    tool: {"version": version} for tool, version in RECORD["scope"]["versions"].items()
}
ENVIRONMENT = dict(guard.TELEMETRY)
RELEASE = {"ID": "ubuntu", "VERSION_ID": "26.04"}
IDENTITY: dict[str, Any] = json.loads(guard.REPOSITORY.read_text())
REPO = f"{IDENTITY['owner']}/{IDENTITY['name']}"
REPO_ID = str(IDENTITY["repository_id"])
CALLER = {
    "GITHUB_ACTIONS": "true",
    "GITHUB_REPOSITORY": REPO,
    "GITHUB_REPOSITORY_ID": REPO_ID,
    "GITHUB_JOB": "quality",
    "GITHUB_WORKFLOW_REF": f"{REPO}/.github/workflows/ci.yml@refs/pull/7/merge",
    "GITHUB_EVENT_NAME": "pull_request",
    "GITHUB_REF": "refs/pull/7/merge",
    "RUNNER_ENVIRONMENT": "github-hosted",
    "RUNNER_OS": "Linux",
    "RUNNER_ARCH": "X64",
}
SAME_REPO = {
    "pull_request": {"head": {"repo": {"id": int(REPO_ID), "full_name": REPO}}}
}


def valid_record() -> dict[str, Any]:
    record = copy.deepcopy(RECORD)
    record["upstream_review"]["checked_at"] = "2026-12-02T00:00:00+00:00"
    record["upstream_review"]["latest_versions"] = dict(record["scope"]["versions"])
    return record


def evaluate(caller: dict[str, str] = CALLER, **overrides: Any) -> dict[str, Any]:
    arguments: dict[str, Any] = {
        "record": valid_record(),
        "event": SAME_REPO,
        "now": NOW,
        "release": RELEASE,
    } | overrides
    environment = arguments.pop("environment", ENVIRONMENT)
    return guard.check(TOOLS, environment, caller, **arguments)


def test_same_repository_pull_request_is_accepted_without_fixing_risk() -> None:
    result = evaluate()
    assert result["status"] == "VALID_REMOTE_TEMPORARY"
    assert result["risk_fixed"] is False and result["scan_exit_codes_unchanged"] is True


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"GITHUB_ACTIONS": "false"}, "GitHub Actions"),
        ({"GITHUB_REPOSITORY_ID": "1"}, "repository"),
        ({"GITHUB_JOB": "plan"}, "quality job"),
        (
            {
                "GITHUB_WORKFLOW_REF": f"{REPO}/.github/workflows/other.yml@refs/heads/main"
            },
            "calling workflow",
        ),
        ({"GITHUB_EVENT_NAME": "pull_request_target"}, "event"),
        (
            {"GITHUB_EVENT_NAME": "push", "GITHUB_REF": "refs/heads/feature"},
            "only on main",
        ),
        ({"RUNNER_ENVIRONMENT": "self-hosted"}, "GitHub-hosted"),
        ({"ACTIONS_ID_TOKEN_REQUEST_URL": "https://token"}, "OIDC"),
        ({"AWS_ACCESS_KEY_ID": "x"}, "credentials"),
    ],
)
def test_context_deviations_are_refused(change: dict[str, str], reason: str) -> None:
    with pytest.raises(ValueError, match=reason):
        evaluate(CALLER | change)


def test_fork_pull_requests_keep_scanners_blocked() -> None:
    fork = {"pull_request": {"head": {"repo": {"id": 99, "full_name": "someone/fork"}}}}
    with pytest.raises(ValueError, match="forks"):
        evaluate(event=fork)
    with pytest.raises(ValueError, match="forks"):
        evaluate(event={})


def test_record_conditions_are_enforced() -> None:
    future = valid_record()
    future["upstream_review"]["checked_at"] = "2026-12-02T12:00:01+00:00"
    with pytest.raises(ValueError, match="future"):
        evaluate(record=future)
    with pytest.raises(ValueError, match="validity window"):
        evaluate(now=datetime(2026, 12, 28, 0, 0, tzinfo=UTC))
    renew = valid_record() | {"auto_renew": True}
    with pytest.raises(ValueError, match="renewal"):
        evaluate(record=renew)
    suspended = valid_record()
    suspended["stop_flags"]["owner_suspended"] = True
    with pytest.raises(ValueError, match="reassessment"):
        evaluate(record=suspended)
    with pytest.raises(ValueError, match="telemetry"):
        evaluate(environment={})
    with pytest.raises(ValueError, match="version changed"):
        guard.check(
            TOOLS | {"trivy": {"version": "0.76.2"}},
            ENVIRONMENT,
            CALLER,
            record=valid_record(),
            event=SAME_REPO,
            now=NOW,
            release=RELEASE,
        )


def test_late_upstream_review_warns_but_risk_and_integrity_still_block() -> None:
    """Revisão periódica atrasada: WARNING, sem renovar o aceite nem relaxar outros controles."""
    late = valid_record()
    late["upstream_review"]["checked_at"] = "2026-12-01T11:59:59+00:00"
    result = evaluate(record=late)
    assert result["status"] == "VALID_REMOTE_TEMPORARY"
    assert (
        len(result["warnings"]) == 1
        and "acceptance not renewed" in result["warnings"][0]
    )
    assert evaluate()["warnings"] == []
    with pytest.raises(ValueError, match="validity window"):
        evaluate(record=late, now=datetime(2026, 12, 28, 0, 0, tzinfo=UTC))
    newer = valid_record()
    newer["upstream_review"]["checked_at"] = "2026-12-01T11:59:59+00:00"
    newer["upstream_review"]["latest_versions"]["trivy"] = "0.78.0"
    with pytest.raises(ValueError, match="new official release"):
        evaluate(record=newer)
    with pytest.raises(ValueError, match="version changed"):
        guard.check(
            TOOLS | {"tflint": {"version": "0.65.0"}},
            ENVIRONMENT,
            CALLER,
            record=late,
            event=SAME_REPO,
            now=NOW,
            release=RELEASE,
        )
    suspended = copy.deepcopy(late)
    suspended["stop_flags"]["new_material_evidence"] = True
    with pytest.raises(ValueError, match="reassessment"):
        evaluate(record=suspended)


def test_versioned_record_is_current_and_new_releases_still_block() -> None:
    assert RECORD["auto_renew"] is False and RECORD["expires_on"] == "2026-12-28"
    reviewed = datetime.fromisoformat(RECORD["upstream_review"]["checked_at"])
    accepted = guard.check(
        TOOLS,
        ENVIRONMENT,
        CALLER,
        record=RECORD,
        event=SAME_REPO,
        now=reviewed,
        release=RELEASE,
    )
    assert accepted["status"] == "VALID_REMOTE_TEMPORARY"
    newer = copy.deepcopy(RECORD)
    newer["upstream_review"]["latest_versions"]["tflint"] = "0.67.0"
    with pytest.raises(ValueError, match="new official release"):
        guard.check(
            TOOLS,
            ENVIRONMENT,
            CALLER,
            record=newer,
            event=SAME_REPO,
            now=reviewed,
            release=RELEASE,
        )

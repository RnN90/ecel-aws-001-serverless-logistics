"""Controles dos jobs autenticados: identidade, P1, integridade do saved plan e resumo sanitizado."""

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import pipeline

ACCOUNT = "123456789012"
NOW = datetime(2026, 12, 2, 15, 0, tzinfo=UTC)
ENV = {
    "GITHUB_REPOSITORY": "RnN90/ecel-aws-001-serverless-logistics",
    "GITHUB_REPOSITORY_ID": "1",
    "GITHUB_SHA": "a" * 40,
    "GITHUB_WORKFLOW_REF": "RnN90/ecel-aws-001-serverless-logistics/.github/workflows/deploy.yml@refs/heads/main",
    "GITHUB_RUN_ID": "42",
    "GITHUB_RUN_ATTEMPT": "1",
}


def change(address: str, actions: list[str]) -> dict[str, object]:
    return {
        "address": address,
        "type": address.split(".")[0],
        "change": {"actions": actions},
    }


def test_identity_requires_exact_ci_role_and_session() -> None:
    arn = f"arn:aws:sts::{ACCOUNT}:assumed-role/ecel-aws-001-ci-plan/gha-42-1-plan"
    ok = {"Account": ACCOUNT, "Arn": arn}
    assert pipeline.identity(
        ok, ACCOUNT, "ecel-aws-001-ci-plan", "gha-42-1-plan"
    ).startswith("PASS")
    for caller in (
        {"Account": "111111111111", "Arn": arn},
        {"Account": ACCOUNT, "Arn": arn.replace("ci-plan", "ci-deploy")},
        {"Account": ACCOUNT, "Arn": arn.replace("gha-42-1-plan", "other")},
        {
            "Account": ACCOUNT,
            "Arn": f"arn:aws:sts::{ACCOUNT}:assumed-role/AWSReservedSSO_X_0/ecel-operator",
        },
    ):
        with pytest.raises(pipeline.Refused):
            pipeline.identity(caller, ACCOUNT, "ecel-aws-001-ci-plan", "gha-42-1-plan")


def test_preflight_blocks_insufficient_unreserved_concurrency() -> None:
    ok = {
        "AccountLimit": {
            "ConcurrentExecutions": 1000,
            "UnreservedConcurrentExecutions": 1000,
        }
    }
    assert pipeline.preflight(ok)["verdict"] == "PASS"
    for unreserved in (10, 105):
        low = {
            "AccountLimit": {
                "ConcurrentExecutions": unreserved,
                "UnreservedConcurrentExecutions": unreserved,
            }
        }
        with pytest.raises(pipeline.Refused, match="P1"):
            pipeline.preflight(low)


def test_tfvars_are_private_and_derive_boundary(tmp_path: Path) -> None:
    out = tmp_path / "lab.tfvars.json"
    pipeline.tfvars(out, ACCOUNT, "owner", tmp_path / "handlers.zip", tmp_path / "web")
    assert out.stat().st_mode & 0o777 == 0o600
    values = json.loads(out.read_text())
    assert (
        values["boundary_arn"]
        == f"arn:aws:iam::{ACCOUNT}:policy/ecel/ecel-aws-001-workload-boundary"
    )
    with pytest.raises(FileExistsError):
        pipeline.tfvars(
            out, ACCOUNT, "owner", tmp_path / "handlers.zip", tmp_path / "web"
        )


def test_session_env_masks_and_never_prints_secrets(tmp_path: Path) -> None:
    github_env = tmp_path / "env"
    assumed = {
        "Credentials": {
            "AccessKeyId": "AKIAEXAMPLE",
            "SecretAccessKey": "secret",
            "SessionToken": "token",
        }
    }
    masks = pipeline.session_env(assumed, github_env)
    assert masks == [
        "::add-mask::AKIAEXAMPLE",
        "::add-mask::secret",
        "::add-mask::token",
    ]
    assert "AWS_SECRET_ACCESS_KEY=secret" in github_env.read_text()
    assumed["Credentials"]["SessionToken"] = "a\nAWS_ROLE_ARN=x"
    with pytest.raises(pipeline.Refused):
        pipeline.session_env(assumed, github_env)


def web_manifest(plan: Path) -> Path:
    return plan.with_name("web-manifest.json")


def verify(record: Any, kind: str, plan: Path, *rest: Any) -> str:
    web = web_manifest(plan) if kind == "apply" else None
    return pipeline.verify(record, kind, plan, *rest, web_manifest=web)


def bundle(tmp_path: Path) -> tuple[Path, Path, Path, dict[str, object]]:
    plan, package, summary = (
        tmp_path / "tfplan",
        tmp_path / "handlers.zip",
        tmp_path / "summary.md",
    )
    plan.write_bytes(b"plan")
    package.write_bytes(b"zip")
    summary.write_text("summary")
    web_manifest(plan).write_text("{}")
    record = pipeline.manifest(
        "apply",
        plan,
        package,
        pipeline.sha256(summary),
        ENV,
        NOW,
        web_manifest(plan),
    )
    return plan, package, summary, record


def test_apply_accepts_only_the_reviewed_plan_of_this_run(tmp_path: Path) -> None:
    plan, package, summary, record = bundle(tmp_path)
    assert verify(
        record, "apply", plan, package, summary, ENV, NOW + timedelta(minutes=30)
    ).startswith("PASS")
    tampered = [
        ({**ENV, "GITHUB_RUN_ID": "43"}, NOW, "apply"),
        ({**ENV, "GITHUB_SHA": "b" * 40}, NOW, "apply"),
        (
            {
                **ENV,
                "GITHUB_WORKFLOW_REF": ENV["GITHUB_WORKFLOW_REF"].replace(
                    "deploy", "cleanup"
                ),
            },
            NOW,
            "apply",
        ),
        (ENV, NOW + timedelta(hours=5), "apply"),
        (ENV, NOW, "destroy"),
    ]
    for environ, now, kind in tampered:
        with pytest.raises(pipeline.Refused):
            verify(record, kind, plan, package, summary, environ, now)
    summary.write_text("resumo diferente do aprovado")
    with pytest.raises(pipeline.Refused, match="summary_sha256"):
        verify(record, "apply", plan, package, summary, ENV, NOW)
    summary.write_text("summary")
    web_manifest(plan).write_text('{"files": {}}')
    with pytest.raises(pipeline.Refused, match="web_manifest_sha256"):
        verify(record, "apply", plan, package, summary, ENV, NOW)
    with pytest.raises(pipeline.Refused, match="frontend"):
        pipeline.verify(record, "apply", plan, package, summary, ENV, NOW)
    web_manifest(plan).write_text("{}")
    plan.write_bytes(b"other plan")
    with pytest.raises(pipeline.Refused, match="plan_sha256"):
        verify(record, "apply", plan, package, summary, ENV, NOW)


def test_manifest_has_no_execution_window(tmp_path: Path) -> None:
    """On-Demand Lifecycle: só a validade de 4 h do plan limita o apply; não há starts_at nem expiração do LAB."""
    plan, package, summary, record = bundle(tmp_path)
    assert record["schema"] == 3 and "starts_at" not in record
    assert verify(
        record, "apply", plan, package, summary, ENV, NOW + timedelta(hours=4)
    ).startswith("PASS")
    with pytest.raises(pipeline.Refused, match="schema|tipo"):
        verify(record | {"schema": 2}, "apply", plan, package, summary, ENV, NOW)


def test_summary_has_no_values_and_enforces_plan_kind() -> None:
    show = {
        "resource_changes": [
            change("aws_sqs_queue.dlq", ["create"]),
            {
                **change("aws_lambda_function.handler", ["no-op"]),
                "change": {"actions": ["no-op"], "after": {"x": "secret"}},
            },
        ]
    }
    text = pipeline.summarize(show, "apply")
    assert "1 to add, 0 to change, 0 to destroy." in text and "secret" not in text
    with pytest.raises(pipeline.Refused, match="cleanup"):
        pipeline.summarize(
            {"resource_changes": [change("aws_sqs_queue.dlq", ["delete", "create"])]},
            "apply",
        )
    with pytest.raises(pipeline.Refused):
        pipeline.summarize(
            {"resource_changes": [change("aws_sqs_queue.dlq", ["update"])]}, "destroy"
        )
    with pytest.raises(pipeline.Refused):
        pipeline.summarize({"resource_changes": []}, "destroy")
    with pytest.raises(pipeline.Refused, match=r"aws_sqs_queue\.dlq \(update\)"):
        pipeline.summarize(
            {"resource_changes": [change("aws_sqs_queue.dlq", ["update"])]}, "noop"
        )
    assert "0 to add" in pipeline.summarize({"resource_changes": []}, "noop")


def test_inventory_and_residuals() -> None:
    state = {
        "values": {
            "root_module": {
                "resources": [
                    {"address": "aws_sqs_queue.x", "mode": "managed"},
                    {"address": "data.x", "mode": "data"},
                ],
                "child_modules": [
                    {
                        "resources": [
                            {
                                "address": "module.queue.aws_sqs_queue.dlq",
                                "mode": "managed",
                            }
                        ]
                    }
                ],
            }
        }
    }
    assert pipeline.inventory(state) == [
        "aws_sqs_queue.x",
        "module.queue.aws_sqs_queue.dlq",
    ]
    assert pipeline.inventory({}) == []
    calls: list[list[str]] = []

    def run(command: list[str]) -> str:
        calls.append(command)
        return '["ecel-aws-001-lab-ingest"]' if command[1] == "lambda" else "[]"

    assert pipeline.residuals(run) == {"functions": ["ecel-aws-001-lab-ingest"]}
    assert len(calls) == len(pipeline.RESIDUAL_QUERIES)
    assert all(command[0] == "aws" and "--no-cli-pager" in command for command in calls)


def test_oidc_token_requires_job_permission(tmp_path: Path) -> None:
    with pytest.raises(pipeline.Refused, match="id-token"):
        pipeline.oidc_token(tmp_path / "token", {})


def role_change(
    actions: list[str], boundary: str | None, before: dict[str, object] | None = None
) -> dict[str, object]:
    trust = json.dumps(
        {
            "Statement": [{"Principal": {"Service": "lambda.amazonaws.com"}}],
            "Version": "2012-10-17",
        }
    )
    after = {"assume_role_policy": trust, "permissions_boundary": boundary, "name": "x"}
    return {
        "address": 'aws_iam_role.function["ingest"]',
        "type": "aws_iam_role",
        "change": {
            "actions": actions,
            "before": before,
            "after": after,
            "after_unknown": {"arn": True},
        },
    }


def test_summary_shows_trust_and_boundary_without_account_id() -> None:
    boundary = "arn:aws:iam::123456789012:policy/ecel/ecel-aws-001-workload-boundary"
    text = pipeline.summarize(
        {"resource_changes": [role_change(["create"], boundary)]}, "apply"
    )
    assert "### Alterações IAM relevantes" in text and "lambda.amazonaws.com" in text
    assert "arn:aws:iam::<account>:policy/ecel/ecel-aws-001-workload-boundary" in text
    assert "123456789012" not in text
    before = {
        "assume_role_policy": json.dumps({"Statement": []}),
        "permissions_boundary": boundary,
    }
    updated = pipeline.summarize(
        {"resource_changes": [role_change(["update"], boundary, before)]}, "apply"
    )
    assert "Trust policy anterior" in updated and "Boundary anterior" not in updated
    for bad in (None, "arn:aws:iam::123456789012:policy/other"):
        with pytest.raises(pipeline.Refused, match="boundary"):
            pipeline.summarize(
                {"resource_changes": [role_change(["create"], bad)]}, "apply"
            )


def test_web_role_and_backend_roles_never_swap_boundaries() -> None:
    policy = "arn:aws:iam::123456789012:policy/ecel/ecel-aws-001-"
    for address, name, boundary, accepted in (
        ("aws_iam_role.web_user", "ecel-aws-001-lab-web-user", "web", True),
        ("aws_iam_role.web_user", "ecel-aws-001-lab-web-user", "workload", False),
        ("aws_iam_role.web_user", "ecel-aws-001-lab-query", "web", False),
        ('aws_iam_role.function["query"]', "ecel-aws-001-lab-query", "web", False),
        ("aws_iam_role.other", "ecel-aws-001-lab-web-user", "web", False),
    ):
        role: Any = role_change(["create"], f"{policy}{boundary}-boundary")
        role["address"] = address
        role["change"]["after"]["name"] = name
        if accepted:
            assert "web-boundary" in pipeline.summarize(
                {"resource_changes": [role]}, "apply"
            )
        else:
            with pytest.raises(pipeline.Refused):
                pipeline.summarize({"resource_changes": [role]}, "apply")


ACCOUNT = "123456789012"
ESM_UUID = "861e0d5a-da25-4e79-956b-65693d976dff"
ESM = f"arn:aws:lambda:us-east-1:{ACCOUNT}:event-source-mapping:{ESM_UUID}"
NOT_FOUND = "An error occurred (ResourceNotFoundException) when calling the GetEventSourceMapping operation"


class Clock:
    """Relógio e sleep falsos: o tempo só avança pelos sleeps registrados."""

    def __init__(self) -> None:
        self.now, self.sleeps = 0.0, []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _inventory(*tagged_rounds: list[str]) -> Any:
    """Tagging API devolve, a cada rodada, a lista seguinte; as demais categorias, vazias."""
    rounds = iter(tagged_rounds)
    calls = []

    def run(command: list[str]) -> str:
        calls.append(command[1])
        if command[1] == "resourcegroupstaggingapi":
            return json.dumps(next(rounds))
        return "[]"

    run.calls = calls  # type: ignore[attr-defined]
    return run


def _probe(returncode: int, stderr: str = "") -> Any:
    seen = []

    def probe(command: list[str]) -> tuple[int, str, str]:
        seen.append(command)
        return returncode, "", stderr

    probe.seen = seen  # type: ignore[attr-defined]
    return probe


def test_reconcile_empty_inventory_passes_immediately_without_sleep() -> None:
    clock, probe = Clock(), _probe(0)
    result = pipeline.reconcile(_inventory([]), probe, clock, clock.sleep)
    assert (result["verdict"], result["attempts"], clock.sleeps) == ("PASS", 1, [])
    assert probe.seen == []  # type: ignore[attr-defined]


def test_reconcile_tagging_lag_converges_after_native_not_found() -> None:
    clock, probe = Clock(), _probe(254, NOT_FOUND)
    run = _inventory([ESM], [ESM], [])
    result = pipeline.reconcile(run, probe, clock, clock.sleep)
    assert result["verdict"] == "PASS" and result["attempts"] == 3
    assert clock.sleeps == [15.0, 30.0] and result["elapsed_seconds"] == 45.0
    # Reconsulta só a categoria afetada; a API nativa é consultada pelo UUID.
    assert run.calls.count("lambda") == 1  # type: ignore[attr-defined]
    assert [h["categories"] for h in result["history"][1:]] == [["tagged"], ["tagged"]]
    assert probe.seen[0][:5] == [
        "aws",
        "lambda",
        "get-event-source-mapping",
        "--uuid",
        ESM_UUID,
    ]  # type: ignore[attr-defined]
    assert result["history"][0]["native"] == {ESM.replace(ACCOUNT, "***"): "absent"}
    assert ACCOUNT not in json.dumps(result)


@pytest.mark.parametrize(
    ("arn", "error"),
    [
        (f"arn:aws:cloudfront::{ACCOUNT}:distribution/E1ABC", "NoSuchDistribution"),
        (
            f"arn:aws:cognito-idp:us-east-1:{ACCOUNT}:userpool/us-east-1_aBc",
            "ResourceNotFoundException",
        ),
        (
            f"arn:aws:cognito-identity:us-east-1:{ACCOUNT}:identitypool/us-east-1:{ESM_UUID}",
            "ResourceNotFoundException",
        ),
        (f"arn:aws:s3:::ecel-aws-001-lab-web-{ACCOUNT}", "NoSuchBucket"),
    ],
)
def test_reconcile_frontend_needs_the_native_not_found(arn: str, error: str) -> None:
    for code, stderr, verdict in (
        (254, f"An error occurred ({error}) when calling", "PASS"),
        (254, "An error occurred (AccessDenied) when calling", "FAIL"),
        (0, "", "FAIL"),
    ):
        clock = Clock()
        result = pipeline.reconcile(
            _inventory([arn], []), _probe(code, stderr), clock, clock.sleep
        )
        assert result["verdict"] == verdict, stderr


USER_POOL = f"arn:aws:cognito-idp:us-east-1:{ACCOUNT}:userpool/us-east-1_aBc123"
IDENTITY_POOL = (
    f"arn:aws:cognito-identity:us-east-1:{ACCOUNT}:identitypool/us-east-1:{ESM_UUID}"
)
POOL_NOT_FOUND = "An error occurred (ResourceNotFoundException) when calling"


def _pool_probe(
    returncode: int, stderr: str = "", sts: tuple[int, str] = (0, ACCOUNT + "\n")
) -> Any:
    seen = []

    def probe(command: list[str]) -> tuple[int, str, str]:
        seen.append(command)
        if command[1] == "sts":
            return (*sts, "")
        return returncode, "", stderr

    probe.seen = seen  # type: ignore[attr-defined]
    return probe


@pytest.mark.parametrize(
    ("arn", "read"),
    [
        (
            USER_POOL,
            [
                "cognito-idp",
                "describe-user-pool",
                "--user-pool-id",
                "us-east-1_aBc123",
            ],
        ),
        (
            IDENTITY_POOL,
            [
                "cognito-identity",
                "describe-identity-pool",
                "--identity-pool-id",
                f"us-east-1:{ESM_UUID}",
            ],
        ),
    ],
)
def test_reconcile_deleted_pool_passes_and_is_recorded(
    arn: str, read: list[str]
) -> None:
    clock, probe = Clock(), _pool_probe(254, POOL_NOT_FOUND)
    result = pipeline.reconcile(_inventory([arn]), probe, clock, clock.sleep)
    assert (result["verdict"], result["residuals"], clock.sleeps) == ("PASS", {}, [])
    assert result["listed_but_absent"] == [arn.replace(ACCOUNT, "***")]
    # A leitura nativa consulta o mesmo ID do ARN listado no índice.
    assert probe.seen[0][1:5] == read
    assert ACCOUNT not in json.dumps(result)


@pytest.mark.parametrize("arn", [USER_POOL, IDENTITY_POOL])
@pytest.mark.parametrize(
    ("returncode", "stderr"),
    [
        (0, ""),
        (254, "An error occurred (AccessDeniedException) when calling"),
        (254, "An error occurred (NotAuthorizedException) when calling"),
        (254, "An error occurred (TooManyRequestsException) when calling"),
        (254, "An error occurred (InternalErrorException) when calling"),
        (124, "timeout"),
    ],
)
def test_reconcile_pool_without_not_found_fails(
    arn: str, returncode: int, stderr: str
) -> None:
    clock = Clock()
    result = pipeline.reconcile(
        _inventory([arn]), _pool_probe(returncode, stderr), clock, clock.sleep
    )
    assert (result["verdict"], result["listed_but_absent"]) == ("FAIL", [])


@pytest.mark.parametrize(
    ("arn", "sts"),
    [
        (USER_POOL.replace(ACCOUNT, "999999999999"), (0, ACCOUNT)),
        (USER_POOL.replace("us-east-1", "us-west-2"), (0, ACCOUNT)),
        (USER_POOL.replace("us-east-1_", "us-west-2_"), (0, ACCOUNT)),
        (USER_POOL, (254, "")),
        (IDENTITY_POOL.replace(ACCOUNT, "999999999999"), (0, ACCOUNT)),
        (IDENTITY_POOL.replace("us-east-1", "us-west-2"), (0, ACCOUNT)),
        (IDENTITY_POOL.replace("/us-east-1", "/us-west-2"), (0, ACCOUNT)),
        (IDENTITY_POOL, (254, "")),
        # Outros tipos continuam exigindo a convergência do índice.
        (ESM, (0, ACCOUNT)),
    ],
)
def test_reconcile_exception_is_only_for_this_account_and_region(
    arn: str, sts: tuple[int, str]
) -> None:
    clock = Clock()
    result = pipeline.reconcile(
        _inventory(*([[arn]] * 20)),
        _pool_probe(254, POOL_NOT_FOUND, sts),
        clock,
        clock.sleep,
    )
    assert (result["verdict"], result["listed_but_absent"]) == ("FAIL", [])


@pytest.mark.parametrize(
    ("arn", "service", "category"),
    [
        (USER_POOL, "cognito-idp", "user_pools"),
        (IDENTITY_POOL, "cognito-identity", "identity_pools"),
    ],
)
def test_reconcile_deleted_pool_does_not_hide_other_residuals(
    arn: str, service: str, category: str
) -> None:
    clock, probe = Clock(), _pool_probe(254, POOL_NOT_FOUND)
    # O Event Source Mapping ainda precisa sumir do índice.
    result = pipeline.reconcile(
        _inventory([arn, ESM], [arn]), probe, clock, clock.sleep
    )
    assert (result["verdict"], clock.sleeps) == ("PASS", [15.0])

    def run(command: list[str]) -> str:
        if command[1] == "resourcegroupstaggingapi":
            return json.dumps([arn])
        return '["ecel-aws-001-lab-web"]' if command[1] == service else "[]"

    result = pipeline.reconcile(run, probe, clock, clock.sleep)
    assert result["verdict"] == "FAIL" and category in result["residuals"]


def test_reconcile_persistent_mapping_fails_without_retry() -> None:
    clock = Clock()
    result = pipeline.reconcile(_inventory([ESM]), _probe(0), clock, clock.sleep)
    assert (result["verdict"], result["attempts"], clock.sleeps) == ("FAIL", 1, [])
    assert result["residuals"] == {"tagged": [ESM.replace(ACCOUNT, "***")]}


def test_reconcile_unprovable_absence_fails() -> None:
    for stderr, code in (
        (
            "An error occurred (AccessDeniedException) when calling the GetEventSourceMapping operation",
            254,
        ),
        ("An error occurred (TooManyRequestsException)", 254),
        ("timeout", 124),
    ):
        clock = Clock()
        result = pipeline.reconcile(
            _inventory([ESM]), _probe(code, stderr), clock, clock.sleep
        )
        assert (result["verdict"], clock.sleeps) == ("FAIL", []), stderr


def test_reconcile_other_residuals_fail_without_retry() -> None:
    clock = Clock()
    other = f"arn:aws:sqs:us-east-1:{ACCOUNT}:ecel-aws-001-lab-work"
    result = pipeline.reconcile(
        _inventory([ESM, other]), _probe(254, NOT_FOUND), clock, clock.sleep
    )
    assert (result["verdict"], clock.sleeps) == ("FAIL", [])

    def run(command: list[str]) -> str:
        if command[1] == "resourcegroupstaggingapi":
            return json.dumps([ESM])
        return (
            json.dumps(["ecel-aws-001-lab-ingest"]) if command[1] == "lambda" else "[]"
        )

    result = pipeline.reconcile(run, _probe(254, NOT_FOUND), clock, clock.sleep)
    assert result["verdict"] == "FAIL" and set(result["residuals"]) == {
        "tagged",
        "functions",
    }


def test_reconcile_query_failure_fails_closed() -> None:
    clock = Clock()

    def run(command: list[str]) -> str:
        raise TimeoutError("throttled")

    result = pipeline.reconcile(run, _probe(0), clock, clock.sleep)
    assert (result["verdict"], result["history"][0]["error"]) == (
        "FAIL",
        "TimeoutError",
    )


def test_reconcile_deadline_exceeded_fails() -> None:
    clock = Clock()
    run = _inventory(*([[ESM]] * 20))
    result = pipeline.reconcile(run, _probe(254, NOT_FOUND), clock, clock.sleep)
    assert result["verdict"] == "FAIL" and "600" in result["reason"]
    assert sum(clock.sleeps) <= pipeline.RECONCILE_DEADLINE
    assert clock.sleeps == [15.0, 30.0, 60.0, 120.0, 120.0, 120.0, 120.0]


def test_residuals_command_prints_and_refuses(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        pipeline,
        "reconcile",
        lambda *args: {"verdict": "FAIL", "residuals": {"tagged": ["x"]}},
    )
    assert pipeline.main(["residuals"]) == 3
    assert '"verdict": "FAIL"' in capsys.readouterr().out

"""Guard da DECISION-06: TFLint e Trivy no runner, somente no job quality deste repositório.

Segue o modelo do RB-002 (contexto do runner verificado, fail-closed) e o registro datado da RS-001
(validade do aceite sem renovação automática). Não corrige findings nem altera exit codes.

Separação de controles: integridade (versão homologada, verificada por SHA-256 antes do hook), aceitação
de risco (validade, stop_flags, escopo) e execução bloqueiam. O monitoramento upstream só bloqueia quando a
revisão registra release oficial nova ou tem data futura; uma revisão periódica atrasada vira WARNING.
"""

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

RECORD = (
    Path(__file__).resolve().parents[1] / "governance/remote-scanner-acceptance.json"
)
# Identidade do repositório aprovado (owner, name e repository_id): dado de governance/repository.json, para que
# uma reprodução em outro repositório ajuste o vínculo sem alterar código nem desabilitar controles.
REPOSITORY = Path(__file__).resolve().parents[1] / "governance/repository.json"
# Credenciais cloud ou a capacidade de pedir token OIDC (id-token: write) invalidam o aceite.
CREDENTIALS = (
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "AWS_ROLE_ARN",
    "AWS_WEB_IDENTITY_TOKEN_FILE",
    "AZURE_CLIENT_ID",
    "AZURE_CLIENT_SECRET",
    "AZURE_TENANT_ID",
    "AZURE_FEDERATED_TOKEN_FILE",
    "ARM_CLIENT_ID",
    "ARM_CLIENT_SECRET",
    "ARM_USE_OIDC",
    "ACTIONS_ID_TOKEN_REQUEST_URL",
    "ACTIONS_ID_TOKEN_REQUEST_TOKEN",
)
TELEMETRY = {
    "OTEL_SDK_DISABLED": "true",
    "OTEL_TRACES_EXPORTER": "none",
    "OTEL_METRICS_EXPORTER": "none",
    "OTEL_LOGS_EXPORTER": "none",
    "TRIVY_DISABLE_TELEMETRY": "true",
}
EVENTS = {"pull_request", "push", "workflow_dispatch"}


def os_release(path: Path = Path("/etc/os-release")) -> dict[str, str]:
    values = {}
    for line in path.read_text().splitlines():
        key, _, value = line.partition("=")
        values[key] = value.strip().strip('"')
    return values


def check(
    tools: dict[str, Any],
    environment: dict[str, str],
    caller: dict[str, str],
    *,
    record: dict[str, Any] | None = None,
    repository: dict[str, Any] | None = None,
    event: dict[str, Any] | None = None,
    now: datetime | None = None,
    release: dict[str, str] | None = None,
) -> dict[str, Any]:
    def deny(reason: str) -> None:
        raise ValueError("DECISION-06 remote scanner execution refused: " + reason)

    record = record if record is not None else json.loads(RECORD.read_text())
    now = now or datetime.now(UTC)
    scope = record["scope"]
    repository = (
        repository if repository is not None else json.loads(REPOSITORY.read_text())
    )
    full_name = f"{repository['owner']}/{repository['name']}"
    repository_id = str(repository["repository_id"])
    if (
        record.get("decision") != "DECISION-06"
        or record.get("status") != "APPROVED_WITH_CONDITIONS"
    ):
        deny("acceptance is not approved with conditions")
    if record.get("auto_renew") is not False:
        deny("automatic renewal is forbidden")
    if (
        not date.fromisoformat(record["approved_on"])
        <= now.date()
        < date.fromisoformat(record["expires_on"])
    ):
        deny("outside validity window; automatic renewal is forbidden")
    if any(record.get("stop_flags", {}).values()):
        deny("interruption/reassessment condition recorded")
    if caller.get("GITHUB_ACTIONS", "").lower() != "true":
        deny("not a GitHub Actions context")
    if not repository_id.isdigit() or (
        caller.get("GITHUB_REPOSITORY"),
        caller.get("GITHUB_REPOSITORY_ID"),
    ) != (full_name, repository_id):
        deny("repository outside approved scope")
    if caller.get("GITHUB_JOB") != scope["job"]:
        deny("only the quality job is approved")
    workflow = caller.get("GITHUB_WORKFLOW_REF", "").partition("@")[0]
    if workflow not in {f"{full_name}/{path}" for path in scope["caller_workflows"]}:
        deny("calling workflow outside approved scope")
    name = caller.get("GITHUB_EVENT_NAME", "")
    if name not in EVENTS:
        deny("event outside approved scope")
    if (
        name in {"push", "workflow_dispatch"}
        and caller.get("GITHUB_REF") != "refs/heads/main"
    ):
        deny("push and dispatch are approved only on main")
    if name == "pull_request":
        if event is None:
            path = caller.get("GITHUB_EVENT_PATH")
            if not path:
                deny("pull_request event payload unavailable")
            event = json.loads(Path(str(path)).read_text())
        head = (event.get("pull_request") or {}).get("head", {}).get("repo") or {}
        if str(head.get("id")) != repository_id or head.get("full_name") != full_name:
            deny("pull requests from forks keep the scanners BLOCKED")
    runner = (
        caller.get("RUNNER_ENVIRONMENT"),
        caller.get("RUNNER_OS"),
        caller.get("RUNNER_ARCH"),
    )
    if runner != ("github-hosted", "Linux", "X64"):
        deny("only standard GitHub-hosted Linux X64 runners are approved")
    release = release if release is not None else os_release()
    if (release.get("ID"), release.get("VERSION_ID")) != ("ubuntu", "26.04"):
        deny("runner image is not ubuntu-26.04")
    if any(caller.get(item) for item in CREDENTIALS):
        deny("cloud credentials or OIDC token request present")
    if any(key.startswith(("AWS_", "AZURE_", "ARM_")) for key in environment):
        deny("cloud configuration in the child environment")
    if any(environment.get(key) != value for key, value in TELEMETRY.items()):
        deny("telemetry controls changed")
    for tool, version in scope["versions"].items():
        if tools[tool]["version"] != version:
            deny("affected tool version changed: " + tool)
    review = record["upstream_review"]
    age = (now - datetime.fromisoformat(review["checked_at"])).total_seconds()
    if age < 0:
        deny("upstream review dated in the future")
    warnings = []
    if age > review["maximum_age_hours"] * 3600:
        warnings.append(
            "WARNING: upstream review older than "
            f"{review['maximum_age_hours']} h; recheck official releases (acceptance not renewed)"
        )
    if any(
        review["latest_versions"][tool] != version
        for tool, version in scope["versions"].items()
    ):
        deny("new official release requires reassessment")
    return {
        "decision": "DECISION-06",
        "status": "VALID_REMOTE_TEMPORARY",
        "expires_on": record["expires_on"],
        "repository": full_name,
        "event": name,
        "sha": caller.get("GITHUB_SHA"),
        "run_id": caller.get("GITHUB_RUN_ID"),
        "upstream_checked_at": review["checked_at"],
        "warnings": warnings,
        "risk_fixed": False,
        "scan_exit_codes_unchanged": True,
    }

"""Guard do aceite remoto temporário: somente a primeira homologação manual, no escopo e prazo aprovados.

Não corrige findings nem altera exit codes. Qualquer desvio de contexto bloqueia (fail-closed).
"""
from datetime import date, datetime, UTC
from pathlib import Path

SCOPE = {
    "decision": "RB-002",
    "repositories": ("RnN90/enterprise-cloud-labs-template", "RnN90/enterprise-cloud-labs-modules"),
    "event": "workflow_dispatch",
    "ref": "refs/heads/main",
    "approved_on": "2026-11-29",
    "expires_on": "2026-12-06",
    "versions": {"tflint": "0.66.0", "trivy": "0.76.2"},
    # O run 1 de cada workflow foi consumido por uma falha de parse sem jobs (29/11/2026);
    # o limite admite somente um dispatch, com no máximo uma reexecução.
    "max_run_number": 2,
    "max_run_attempt": 2,
    "tool_timeout_seconds": 120,
}
# Credenciais cloud ou OIDC no contexto do runner invalidam o aceite.
CREDENTIALS = ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_ROLE_ARN",
               "AWS_WEB_IDENTITY_TOKEN_FILE", "AZURE_CLIENT_ID", "AZURE_CLIENT_SECRET", "AZURE_TENANT_ID",
               "AZURE_FEDERATED_TOKEN_FILE", "ARM_CLIENT_ID", "ARM_CLIENT_SECRET", "ARM_USE_OIDC",
               "ACTIONS_ID_TOKEN_REQUEST_URL", "ACTIONS_ID_TOKEN_REQUEST_TOKEN")
TELEMETRY = {"OTEL_SDK_DISABLED": "true", "OTEL_TRACES_EXPORTER": "none", "OTEL_METRICS_EXPORTER": "none",
             "OTEL_LOGS_EXPORTER": "none", "TRIVY_DISABLE_TELEMETRY": "true"}


def os_release(path=Path("/etc/os-release")):
    values = {}
    for line in path.read_text().splitlines():
        key, _, value = line.partition("=")
        values[key] = value.strip().strip('"')
    return values


def check(tools, environment, caller, *, now=None, release=None):
    def deny(reason):
        raise ValueError("RB-002 remote execution refused: " + reason)

    now = now or datetime.now(UTC)
    if not date.fromisoformat(SCOPE["approved_on"]) <= now.date() < date.fromisoformat(SCOPE["expires_on"]):
        deny("outside validity window; automatic renewal is forbidden")
    if caller.get("GITHUB_ACTIONS", "").lower() != "true":
        deny("not a GitHub Actions context")
    if caller.get("GITHUB_REPOSITORY") not in SCOPE["repositories"]:
        deny("repository outside approved scope")
    if caller.get("GITHUB_EVENT_NAME") != SCOPE["event"] or caller.get("GITHUB_REF") != SCOPE["ref"]:
        deny("only manual workflow_dispatch on main is approved")
    if (caller.get("RUNNER_ENVIRONMENT"), caller.get("RUNNER_OS"), caller.get("RUNNER_ARCH")) != ("github-hosted", "Linux", "X64"):
        deny("only standard GitHub-hosted Linux X64 runners are approved")
    release = release if release is not None else os_release()
    if (release.get("ID"), release.get("VERSION_ID")) != ("ubuntu", "26.04"):
        deny("runner image is not ubuntu-26.04")
    try:
        number, attempt = int(caller.get("GITHUB_RUN_NUMBER", "")), int(caller.get("GITHUB_RUN_ATTEMPT", ""))
    except ValueError:
        deny("run number/attempt unavailable")
    if number > SCOPE["max_run_number"] or attempt > SCOPE["max_run_attempt"]:
        deny("acceptance covers only the first homologation run and one re-run")
    if any(caller.get(name) for name in CREDENTIALS):
        deny("cloud credentials or OIDC token request present")
    if any(key.startswith(("AWS_", "AZURE_", "ARM_")) for key in environment):
        deny("cloud configuration in the child environment")
    if any(environment.get(key) != value for key, value in TELEMETRY.items()):
        deny("telemetry controls changed")
    for name, version in SCOPE["versions"].items():
        if tools[name]["version"] != version:
            deny("affected tool version changed: " + name)
    return {"decision": SCOPE["decision"], "status": "VALID_REMOTE_TEMPORARY", "expires_on": SCOPE["expires_on"],
            "repository": caller["GITHUB_REPOSITORY"], "sha": caller.get("GITHUB_SHA"), "run_id": caller.get("GITHUB_RUN_ID"),
            "run_number": number, "run_attempt": attempt, "image": caller.get("ImageOS"), "image_version": caller.get("ImageVersion"),
            "tool_timeout_seconds": SCOPE["tool_timeout_seconds"], "risk_fixed": False, "scan_exit_codes_unchanged": True}

"""Controles dos jobs autenticados do Golden Path (deploy.yml e cleanup.yml).

Cada subcomando falha fechado (exit 3) e nunca imprime credenciais, tokens ou valores do plan.
O conteúdo integral do plan e do state não vai para logs nem artifacts públicos: o resumo
publicado contém somente endereços, tipos e ações.
"""

import argparse
import hashlib
import importlib
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "terraform/environments/lab"
BACKEND_KEY = "labs/aws-001/lab/terraform.tfstate"
TERRAFORM_VERSION = "1.15.8"
REGION = "us-east-1"
AUDIENCE = "sts.amazonaws.com"
# P1: as três funções reservam 2 execuções cada; margem mínima conservadora de concorrência não reservada.
RESERVED_BY_LAB = 6
MINIMUM_UNRESERVED = 100
# Um plan aprovado expira: depois disso, novo plan e nova revisão (sem reaproveitar o antigo).
MAX_PLAN_AGE = timedelta(hours=4)
KINDS = ("apply", "destroy")


class Refused(Exception):
    """Condição de segurança não atendida."""


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def utc(value: str) -> datetime:
    if not value.endswith("Z"):
        raise Refused("timestamp sem sufixo Z: " + value)
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def install_terraform(prefix: Path, cache: Path) -> Path:
    """Instala somente o Terraform fixado no lock da toolchain, com SHA-256 verificado."""
    sys.path.insert(0, str(ROOT / "scripts"))
    # Reutiliza a aquisição verificada da toolchain (bootstrap_quality, sem tipagem estrita).
    bootstrap = importlib.import_module("bootstrap_quality")
    fetch, binary = bootstrap.fetch, bootstrap.binary

    lock = json.loads((ROOT / "governance/portable-toolchain.lock.json").read_text())
    tool = lock["tools"]["terraform"]
    if tool["version"] != TERRAFORM_VERSION:
        raise Refused("versão do Terraform diverge da homologada")
    archive, _ = fetch(lock["artifacts"][tool["artifact"]], cache)
    target = prefix / "terraform"
    prefix.mkdir(parents=True, exist_ok=True)
    binary(archive, tool["member"], target)
    return target


def oidc_token(out: Path, environ: dict[str, str]) -> None:
    """Grava o ID token do GitHub (audience STS) em arquivo 0600; o SDK troca por credenciais temporárias."""
    url, token = (
        environ.get("ACTIONS_ID_TOKEN_REQUEST_URL"),
        environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN"),
    )
    if not url or not token:
        raise Refused("job sem permissão id-token: write")
    separator = "&" if urllib.parse.urlparse(url).query else "?"
    request = urllib.request.Request(
        url + separator + urllib.parse.urlencode({"audience": AUDIENCE}),
        headers={"Authorization": "Bearer " + token},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        value = json.load(response)["value"]
    descriptor = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        stream.write(value)


def session_env(assumed: dict[str, Any], github_env: Path) -> list[str]:
    """Mascara e exporta as credenciais STS do job (1 h); nunca as imprime em claro."""
    credentials = assumed["Credentials"]
    names = {
        "AWS_ACCESS_KEY_ID": credentials["AccessKeyId"],
        "AWS_SECRET_ACCESS_KEY": credentials["SecretAccessKey"],
        "AWS_SESSION_TOKEN": credentials["SessionToken"],
    }
    if any(not value or "\n" in value for value in names.values()):
        raise Refused("resposta STS inválida")
    with github_env.open("a") as stream:
        for name, value in names.items():
            stream.write(f"{name}={value}\n")
    return [f"::add-mask::{value}" for value in names.values()]


RESIDUAL_QUERIES = {
    "tagged": [
        "resourcegroupstaggingapi",
        "get-resources",
        "--tag-filters",
        "Key=lab_id,Values=aws-001",
        "--query",
        "ResourceTagMappingList[].ResourceARN",
    ],
    "functions": [
        "lambda",
        "list-functions",
        "--query",
        "Functions[?starts_with(FunctionName, 'ecel-aws-001-lab')].FunctionName",
    ],
    "queues": [
        "sqs",
        "list-queues",
        "--queue-name-prefix",
        "ecel-aws-001-lab",
        "--query",
        "QueueUrls",
    ],
    "tables": [
        "dynamodb",
        "list-tables",
        "--query",
        "TableNames[?starts_with(@, 'ecel-aws-001-lab')]",
    ],
    "buses": [
        "events",
        "list-event-buses",
        "--name-prefix",
        "ecel-aws-001-lab",
        "--query",
        "EventBuses[].Name",
    ],
    "lambda_logs": [
        "logs",
        "describe-log-groups",
        "--log-group-name-prefix",
        "/aws/lambda/ecel-aws-001-lab",
        "--query",
        "logGroups[].logGroupName",
    ],
    "api_logs": [
        "logs",
        "describe-log-groups",
        "--log-group-name-prefix",
        "/aws/apigateway/ecel-aws-001-lab",
        "--query",
        "logGroups[].logGroupName",
    ],
    "roles": [
        "iam",
        "list-roles",
        "--path-prefix",
        "/ecel/aws-001/",
        "--query",
        "Roles[].RoleName",
    ],
    "apis": [
        "apigatewayv2",
        "get-apis",
        "--query",
        "Items[?starts_with(Name, 'ecel-aws-001-lab')].Name",
    ],
    "alarms": [
        "cloudwatch",
        "describe-alarms",
        "--alarm-name-prefix",
        "ecel-aws-001-lab",
        "--query",
        "MetricAlarms[].AlarmName",
    ],
    "distributions": [
        "cloudfront",
        "list-distributions",
        "--query",
        "DistributionList.Items[?starts_with(Comment, 'ecel-aws-001-lab')].Id",
    ],
    "origin_access_controls": [
        "cloudfront",
        "list-origin-access-controls",
        "--query",
        "OriginAccessControlList.Items[?starts_with(Name, 'ecel-aws-001-lab')].Name",
    ],
    "response_headers_policies": [
        "cloudfront",
        "list-response-headers-policies",
        "--type",
        "custom",
        "--query",
        "ResponseHeadersPolicyList.Items[].ResponseHeadersPolicy.ResponseHeadersPolicyConfig.Name | [?starts_with(@, 'ecel-aws-001-lab')]",
    ],
    "user_pools": [
        "cognito-idp",
        "list-user-pools",
        "--max-results",
        "60",
        "--query",
        "UserPools[?starts_with(Name, 'ecel-aws-001-lab')].Name",
    ],
    "identity_pools": [
        "cognito-identity",
        "list-identity-pools",
        "--max-results",
        "60",
        "--query",
        "IdentityPools[?starts_with(IdentityPoolName, 'ecel-aws-001-lab')].IdentityPoolName",
    ],
}


def residuals(run: Any, names: list[str] | None = None) -> dict[str, list[str]]:
    """Inventário pós-cleanup por tag e por prefixo; resíduo exige reconciliação humana (sem exclusão automática)."""
    found = {}
    for name in names or list(RESIDUAL_QUERIES):
        query = RESIDUAL_QUERIES[name]
        items = (
            json.loads(
                run(["aws", *query, "--output", "json", "--no-cli-pager"]) or "null"
            )
            or []
        )
        if items:
            found[name] = sorted(items)
    return found


# Propagação observada (cleanup 47245221448): o ARN do Event Source Mapping excluído às 01:42:41Z seguia na Resource
# Groups Tagging API às ~01:45:48Z e sumiu até 01:48Z (entre 3 e 6 min). Prazo de 600 s a partir do reconcile,
# cerca do dobro do pior caso observado; backoff crescente. Sem espera quando o inventário já está vazio.
# Frontend (Phase 02.3): mesma regra para os tipos novos. Cada ARN tem a leitura nativa e o único erro que prova ausência.
NATIVE_READS = (
    (
        r"arn:aws:lambda:[a-z0-9-]+:\d{12}:event-source-mapping:([0-9a-f-]{36})",
        ["lambda", "get-event-source-mapping", "--uuid"],
        "ResourceNotFoundException",
    ),
    (
        r"arn:aws:cloudfront::\d{12}:distribution/([A-Z0-9]+)",
        ["cloudfront", "get-distribution", "--id"],
        "NoSuchDistribution",
    ),
    (
        r"arn:aws:cognito-idp:[a-z0-9-]+:\d{12}:userpool/([\w-]+)",
        ["cognito-idp", "describe-user-pool", "--user-pool-id"],
        "ResourceNotFoundException",
    ),
    (
        r"arn:aws:cognito-identity:[a-z0-9-]+:\d{12}:identitypool/([a-z0-9-]+:[0-9a-f-]{36})",
        ["cognito-identity", "describe-identity-pool", "--identity-pool-id"],
        "ResourceNotFoundException",
    ),
    (
        r"arn:aws:s3:::(ecel-aws-001-lab-web-\d{12})",
        ["s3api", "get-bucket-tagging", "--bucket"],
        "NoSuchBucket",
    ),
)
# As tags de um User Pool ou Identity Pool excluído podem aparecer nas APIs por até 30 dias (Cognito Developer Guide,
# "Removing tags"). Só estes dois tipos, nesta região, dispensam a espera pelo índice.
COGNITO_POOLS = (
    r"arn:aws:cognito-idp:us-east-1:(\d{12}):userpool/us-east-1_[A-Za-z0-9]+",
    r"arn:aws:cognito-identity:us-east-1:(\d{12}):identitypool/us-east-1:[0-9a-f-]{36}",
)
RECONCILE_DEADLINE = 600.0
RECONCILE_BACKOFF = (15.0, 30.0, 60.0, 120.0)


def native_state(probe: Any, arn: str) -> str | None:
    """API nativa do serviço: só o erro de inexistência comprova ausência; o resto não prova nada."""
    for pattern, command, missing in NATIVE_READS:
        if match := re.fullmatch(pattern, arn):
            returncode, _, stderr = probe(
                ["aws", *command, match[1], "--output", "json", "--no-cli-pager"]
            )
            if returncode == 0:
                return "present"
            return "absent" if f"({missing})" in stderr else "unknown"
    return None


def deleted_pools(probe: Any, native: dict[str, str]) -> list[str]:
    """Pools do Cognito desta conta e região que o Describe do próprio ID declarou inexistentes."""
    owners = {
        arn: match[1]
        for arn, state in native.items()
        for pattern in COGNITO_POOLS
        if state == "absent" and (match := re.fullmatch(pattern, arn))
    }
    if not owners:
        return []
    command = ["sts", "get-caller-identity", "--query", "Account", "--output", "text"]
    returncode, account, _ = probe(["aws", *command, "--no-cli-pager"])
    return [
        arn
        for arn, owner in owners.items()
        if returncode == 0 and owner == account.strip()
    ]


def masked_ids(value: Any) -> Any:
    """IDs de conta mascarados no diagnóstico (logs e Step Summary)."""
    return json.loads(re.sub(r"(?<!\d)\d{12}(?!\d)", "***", json.dumps(value)))


def reconcile(
    run: Any,
    probe: Any,
    clock: Any,
    sleep: Any,
    deadline: float = RECONCILE_DEADLINE,
    backoff: tuple[float, ...] = RECONCILE_BACKOFF,
) -> dict[str, Any]:
    """Residuals com retentativa limitada só para defasagem comprovada da Tagging API (Evidence-Based Gating).

    Reconsulta apenas as categorias afetadas, e só quando todo resíduo é um ARN de `tagged` previsto em NATIVE_READS
    que a API nativa do serviço declara inexistente. Recurso presente, ausência não comprovada (AccessDenied,
    throttling, timeout), outra categoria, falha de consulta ou prazo excedido: FAIL. PASS só com inventário vazio.
    Exceção: pool do Cognito excluído (deleted_pools) não espera o índice e fica registrado em `listed_but_absent`.
    """
    start, names = clock(), list(RESIDUAL_QUERIES)
    history: list[dict[str, Any]] = []
    absent: list[str] = []

    def record(
        found: dict[str, list[str]], verdict: str, reason: str
    ) -> dict[str, Any]:
        result: dict[str, Any] = masked_ids(
            {
                "residuals": found,
                "listed_but_absent": absent,
                "verdict": verdict,
                "reason": reason,
                "attempts": len(history),
                "elapsed_seconds": round(clock() - start, 1),
                "history": history,
            }
        )
        return result

    while True:
        try:
            found = residuals(run, names)
        except Exception as error:  # noqa: BLE001 - qualquer falha de consulta é fail-closed
            history.append(
                {
                    "attempt": len(history) + 1,
                    "categories": names,
                    "error": type(error).__name__,
                }
            )
            return record(
                {}, "FAIL", "consulta de inventário falhou: ausência não comprovada"
            )
        tagged = found.get("tagged", [])
        native = {
            arn: state
            for arn in tagged
            if (state := native_state(probe, arn)) is not None
        }
        history.append(
            {
                "attempt": len(history) + 1,
                "elapsed_seconds": round(clock() - start, 1),
                "categories": names,
                "found": found,
                "native": native,
            }
        )
        if not found:
            return record({}, "PASS", "inventário vazio")
        lagging = (
            set(found) == {"tagged"}
            and len(native) == len(tagged)
            and set(native.values()) == {"absent"}
        )
        if not lagging:
            return record(
                found,
                "FAIL",
                "resíduo existente ou ausência não comprovada pela API nativa",
            )
        absent = deleted_pools(probe, native)
        if set(absent) == set(tagged):
            return record({}, "PASS", "só pools do Cognito excluídos no índice de tags")
        wait = backoff[min(len(history) - 1, len(backoff) - 1)]
        if clock() - start + wait > deadline:
            return record(
                found, "FAIL", f"Tagging API sem convergência em {deadline:.0f} s"
            )
        sleep(wait)
        names = sorted(found)


def identity(caller: dict[str, Any], account: str, role: str, session: str) -> str:
    """A sessão precisa ser exatamente a role CI esperada, na conta esperada."""
    expected = f"arn:aws:sts::{account}:assumed-role/{role}/{session}"
    if caller.get("Account") != account or caller.get("Arn") != expected:
        raise Refused("identidade AWS inesperada")
    return f"PASS: {role}"


def preflight(settings: dict[str, Any]) -> dict[str, Any]:
    limit = settings["AccountLimit"]
    left = limit["UnreservedConcurrentExecutions"] - RESERVED_BY_LAB
    result = {
        "ConcurrentExecutions": limit["ConcurrentExecutions"],
        "UnreservedConcurrentExecutions": limit["UnreservedConcurrentExecutions"],
        "reserved_by_lab": RESERVED_BY_LAB,
        "unreserved_after": left,
        "minimum_unreserved_conservative": MINIMUM_UNRESERVED,
        "verdict": "PASS" if left >= MINIMUM_UNRESERVED else "FAIL",
    }
    if left < MINIMUM_UNRESERVED:
        raise Refused("preflight P1 reprovado: " + json.dumps(result))
    return result


def tfvars(out: Path, account: str, owner: str, package: Path, web: Path) -> None:
    values = {
        "account_id": account,
        "owner": owner,
        "boundary_arn": f"arn:aws:iam::{account}:policy/ecel/ecel-aws-001-workload-boundary",
        "package_path": str(package),
        "web_path": str(web),
    }
    descriptor = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        json.dump(values, stream)


def context(environ: dict[str, str]) -> dict[str, str]:
    keys = {
        "repository": "GITHUB_REPOSITORY",
        "repository_id": "GITHUB_REPOSITORY_ID",
        "commit": "GITHUB_SHA",
        "workflow_ref": "GITHUB_WORKFLOW_REF",
        "run_id": "GITHUB_RUN_ID",
    }
    values = {name: environ.get(variable, "") for name, variable in keys.items()}
    if not all(values.values()):
        raise Refused("contexto do workflow incompleto")
    return values


def web_sha256(kind: str, web_manifest: Path | None) -> str | None:
    """Só o apply publica o frontend, e nunca sem o manifest do Quality."""
    if (kind == "apply") != (web_manifest is not None):
        raise Refused("manifest do frontend ausente ou inesperado")
    return sha256(web_manifest) if web_manifest else None


def manifest(
    kind: str,
    plan: Path,
    package: Path,
    summary_sha256: str,
    environ: dict[str, str],
    now: datetime,
    web_manifest: Path | None = None,
) -> dict[str, Any]:
    if kind not in KINDS:
        raise Refused("tipo de plan desconhecido")
    return {
        "schema": 3,
        **context(environ),
        "plan_run_attempt": environ.get("GITHUB_RUN_ATTEMPT", ""),
        "kind": kind,
        "created_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "terraform_version": TERRAFORM_VERSION,
        "lock_sha256": sha256(LAB / ".terraform.lock.hcl"),
        "backend_key": BACKEND_KEY,
        "plan_sha256": sha256(plan),
        "package_sha256": sha256(package),
        "package_path": str(package),
        "web_manifest_sha256": web_sha256(kind, web_manifest),
        "summary_sha256": summary_sha256,
    }


def verify(
    record: dict[str, Any],
    kind: str,
    plan: Path,
    package: Path,
    summary: Path,
    environ: dict[str, str],
    now: datetime,
    web_manifest: Path | None = None,
) -> str:
    """O apply aceita somente o plan revisado desta execução, deste commit e desta toolchain.

    O resumo aprovado também é vinculado: o workflow o regenera do plan a aplicar e compara byte a byte.
    """
    if record.get("schema") != 3 or record.get("kind") != kind:
        raise Refused("manifest de outro tipo de plan")
    for name, value in context(environ).items():
        if record.get(name) != value:
            raise Refused("manifest de outra execução, commit ou workflow: " + name)
    expected: dict[str, str | None] = {
        "terraform_version": TERRAFORM_VERSION,
        "backend_key": BACKEND_KEY,
        "lock_sha256": sha256(LAB / ".terraform.lock.hcl"),
        "plan_sha256": sha256(plan),
        "package_sha256": sha256(package),
        "package_path": str(package),
        "web_manifest_sha256": web_sha256(kind, web_manifest),
        "summary_sha256": sha256(summary),
    }
    for field, wanted in expected.items():
        if record.get(field) != wanted:
            raise Refused("integridade divergente: " + field)
    created = utc(record["created_at"])
    if not created <= now <= created + MAX_PLAN_AGE:
        raise Refused("plan expirado: gere novo plan e nova revisão")
    return "PASS: plan " + str(record["plan_sha256"])


def changes(show: dict[str, Any]) -> list[tuple[str, str, list[str]]]:
    rows = []
    for item in show.get("resource_changes", []):
        actions = item["change"]["actions"]
        if actions in (["no-op"], ["read"]):
            continue
        rows.append((item["address"], item["type"], actions))
    return rows


BOUNDARY_SUFFIX = ":policy/ecel/ecel-aws-001-workload-boundary"
WEB_BOUNDARY_SUFFIX = ":policy/ecel/ecel-aws-001-web-boundary"
WEB_ROLE = "ecel-aws-001-lab-web-user"
UNKNOWN = "(conhecido somente após o apply)"


def masked(value: str) -> str:
    """Repositório público: o ID da conta nunca aparece no resumo."""
    return re.sub(r"\b\d{12}\b", "<account>", value)


def canonical_policy(value: Any) -> str:
    if not isinstance(value, str):
        return UNKNOWN
    return masked(json.dumps(json.loads(value), indent=2, sort_keys=True))


def iam_details(show: dict[str, Any]) -> list[str]:
    """Trust policies e permissions boundaries de roles criadas ou alteradas, além da contagem de recursos."""
    lines: list[str] = []
    for item in show.get("resource_changes", []):
        change = item["change"]
        if item["type"] != "aws_iam_role" or not {"create", "update"} & set(
            change["actions"]
        ):
            continue
        after = change.get("after") or {}
        unknown = change.get("after_unknown") or {}
        before = change.get("before") or {}
        boundary = after.get("permissions_boundary")
        if unknown.get("permissions_boundary"):
            raise Refused(
                f"{item['address']}: permissions boundary desconhecida no plan"
            )
        # A role do usuário do frontend usa só a boundary dela; qualquer outra role, só a de workload.
        web = item["address"] == "aws_iam_role.web_user"
        if web != (after.get("name") == WEB_ROLE):
            raise Refused(f"{item['address']}: nome reservado à role do frontend")
        suffix = WEB_BOUNDARY_SUFFIX if web else BOUNDARY_SUFFIX
        if not isinstance(boundary, str) or not boundary.endswith(suffix):
            raise Refused(f"{item['address']}: role sem a boundary exigida no LAB")
        trust = (
            UNKNOWN
            if unknown.get("assume_role_policy")
            else canonical_policy(after.get("assume_role_policy"))
        )
        lines += [
            "",
            f"#### `{item['address']}` ({', '.join(change['actions'])})",
            f"- Permissions boundary: `{masked(boundary)}`",
        ]
        if "update" in change["actions"]:
            if before.get("permissions_boundary") != boundary:
                lines.append(
                    f"- Boundary anterior: `{masked(str(before.get('permissions_boundary')))}`"
                )
            if before.get("assume_role_policy") != after.get("assume_role_policy"):
                lines += [
                    "- Trust policy anterior:",
                    "```json",
                    canonical_policy(before.get("assume_role_policy")),
                    "```",
                ]
        lines += ["- Trust policy:", "```json", trust, "```"]
    return ["", "### Alterações IAM relevantes", *lines] if lines else []


def summarize(show: dict[str, Any], kind: str) -> str:
    """Resumo publicável: endereços, tipos e ações, além de trust e boundary das roles IAM criadas ou alteradas.

    Recusa planos fora do tipo aprovado e roles sem a boundary exigida no LAB.
    """
    rows = changes(show)
    actions = [action for _, _, item in rows for action in item]
    counts = {name: actions.count(name) for name in ("create", "update", "delete")}
    if kind == "apply" and counts["delete"]:
        raise Refused("plan de deploy com exclusão ou substituição: use o cleanup")
    if kind == "destroy" and (
        not rows or any(item != ["delete"] for _, _, item in rows)
    ):
        raise Refused("destroy plan vazio ou com ações além de delete")
    if kind == "noop" and rows:
        details = ", ".join(
            f"{address} ({', '.join(actions)})" for address, _, actions in rows
        )
        raise Refused(f"plan de aceite contém mudanças: {details}")
    lines = [
        f"### Terraform plan ({kind})",
        f"{counts['create']} to add, {counts['update']} to change, {counts['delete']} to destroy.",
        "",
        "| Recurso | Tipo | Ações |",
        "| --- | --- | --- |",
    ]
    lines += [
        f"| `{address}` | {kind_} | {', '.join(item)} |"
        for address, kind_, item in rows
    ]
    lines += iam_details(show)
    return "\n".join(lines) + "\n"


def inventory(state: dict[str, Any]) -> list[str]:
    root = state.get("values", {}).get("root_module", {})
    modules = [root, *root.get("child_modules", [])]
    return sorted(
        r["address"]
        for m in modules
        for r in m.get("resources", [])
        if r["mode"] == "managed"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    install = sub.add_parser("install-terraform")
    install.add_argument("--prefix", type=Path, required=True)
    install.add_argument("--cache", type=Path, required=True)
    token = sub.add_parser("oidc-token")
    token.add_argument("--out", type=Path, required=True)
    who = sub.add_parser("identity")
    who.add_argument("--account", required=True)
    who.add_argument("--role", required=True)
    who.add_argument("--session", required=True)
    credentials = sub.add_parser("session-env")
    credentials.add_argument("--github-env", type=Path, required=True)
    sub.add_parser("residuals")
    sub.add_parser("preflight")
    variables = sub.add_parser("tfvars")
    variables.add_argument("--out", type=Path, required=True)
    variables.add_argument("--account", required=True)
    variables.add_argument("--owner", required=True)
    variables.add_argument("--package", type=Path, required=True)
    variables.add_argument("--web", type=Path, required=True)
    record = sub.add_parser("manifest")
    check = sub.add_parser("verify")
    for item in (record, check):
        item.add_argument("--kind", choices=KINDS, required=True)
        item.add_argument("--plan", type=Path, required=True)
        item.add_argument("--package", type=Path, required=True)
    for item in (record, check):
        item.add_argument("--summary", type=Path, required=True)
        item.add_argument("--web-manifest", type=Path)
    check.add_argument("--manifest", type=Path, required=True)
    summary = sub.add_parser("summarize")
    summary.add_argument("--kind", choices=(*KINDS, "noop"), required=True)
    sub.add_parser("inventory")
    args = parser.parse_args(argv)
    environ, now = dict(os.environ), datetime.now(UTC)
    try:
        if args.command == "install-terraform":
            print(install_terraform(args.prefix, args.cache))
        elif args.command == "oidc-token":
            oidc_token(args.out, environ)
        elif args.command == "session-env":
            print("\n".join(session_env(json.load(sys.stdin), args.github_env)))
        elif args.command == "residuals":
            import subprocess

            def run(command: list[str]) -> str:
                return str(
                    subprocess.run(
                        command, check=True, capture_output=True, text=True, timeout=60
                    ).stdout
                )

            import time

            def probe(command: list[str]) -> tuple[int, str, str]:
                try:
                    done = subprocess.run(
                        command, check=False, capture_output=True, text=True, timeout=60
                    )
                except subprocess.TimeoutExpired:
                    return 124, "", "timeout"
                return done.returncode, done.stdout, done.stderr

            result = reconcile(run, probe, time.monotonic, time.sleep)
            print(json.dumps(result, indent=1))
            if result["verdict"] != "PASS":
                raise Refused(
                    "recursos residuais do LAB: reconciliação humana obrigatória"
                )
        elif args.command == "identity":
            print(identity(json.load(sys.stdin), args.account, args.role, args.session))
        elif args.command == "preflight":
            print(json.dumps(preflight(json.load(sys.stdin))))
        elif args.command == "tfvars":
            tfvars(args.out, args.account, args.owner, args.package, args.web)
        elif args.command == "manifest":
            data = manifest(
                args.kind,
                args.plan,
                args.package,
                sha256(args.summary),
                environ,
                now,
                args.web_manifest,
            )
            print(json.dumps(data, indent=1))
        elif args.command == "verify":
            print(
                verify(
                    json.loads(args.manifest.read_text()),
                    args.kind,
                    args.plan,
                    args.package,
                    args.summary,
                    environ,
                    now,
                    args.web_manifest,
                )
            )
        elif args.command == "summarize":
            print(summarize(json.load(sys.stdin), args.kind), end="")
        elif args.command == "inventory":
            items = inventory(json.load(sys.stdin))
            print(
                json.dumps(
                    {"managed_resources": len(items), "addresses": items}, indent=1
                )
            )
    except Refused as error:
        print("REFUSED: " + str(error), file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

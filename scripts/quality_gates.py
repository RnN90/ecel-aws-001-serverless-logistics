#!/usr/bin/python3
"""Executa Quality Gates sem downloads ou instalação implícita de ferramentas.

Exit0: todos passaram;1: algum gate falhou;3: pré-requisitos bloquearam os gates.
Ferramentas ausentes nunca representam verificação de segurança bem-sucedida.
DEFERRED nunca conta como PASS: o exit 0 indica apenas que nenhum gate executado falhou ou bloqueou,
e a conformidade integral só existe quando nenhum gate está DEFERRED (declarada em conformance.json).
"""

import argparse
from datetime import date, datetime, UTC
import json
import os
from pathlib import Path
import subprocess
import sys

import hashlib

WORKSPACE = Path(__file__).resolve().parents[1]

# Gate secrets: o Gitleaks distribuído tem vulnerabilidades CRITICAL e HIGH sem release corrigida (ECEL-FND-013).
# Exceção temporária aprovada: o gate fica DEFERRED e o binário nunca é executado. Vale somente para execução
# local e de CI sem credenciais cloud; após valid_until o gate bloqueia (fail-closed), sem renovação automática.
SECRETS_EXCEPTION = {
    "finding": "ECEL-FND-013",
    "approved_on": "2026-11-29",
    "valid_until": "2026-12-28",
    "reason": "Gitleaks suspenso (ECEL-FND-013): scanner completo adiado até versão corrigida ou alternativa aprovada. "
              "Controles compensatórios: GitHub Secret Scanning, Push Protection e revisão humana do diff",
}
CLOUD_CREDENTIALS = ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_PROFILE", "AWS_ROLE_ARN",
                     "AWS_WEB_IDENTITY_TOKEN_FILE", "AZURE_CLIENT_ID", "AZURE_CLIENT_SECRET", "AZURE_FEDERATED_TOKEN_FILE",
                     "ARM_CLIENT_ID", "ARM_CLIENT_SECRET", "ARM_USE_OIDC", "ACTIONS_ID_TOKEN_REQUEST_TOKEN")


def secrets_deferred(environment, today=None):
    """Retorna o registro DEFERRED do gate secrets ou recusa (BLOCKED) fora do escopo e do prazo da exceção."""
    today = today or datetime.now(UTC).date()
    if today > date.fromisoformat(SECRETS_EXCEPTION["valid_until"]):
        raise ValueError("secrets gate exception expired on " + SECRETS_EXCEPTION["valid_until"]
                         + "; automatic renewal is forbidden and the affected scanner is never executed")
    if any(environment.get(name) for name in CLOUD_CREDENTIALS):
        raise ValueError("secrets gate exception covers only runs without cloud credentials")
    return {"status": "DEFERRED", "reason": SECRETS_EXCEPTION["reason"], "finding": SECRETS_EXCEPTION["finding"],
            "valid_until": SECRETS_EXCEPTION["valid_until"], "scanner_executed": False, "exit_code": None}


def conformance(results):
    deferred = [r["gate"] for r in results if r["status"] == "DEFERRED"]
    return {"full_conformance": not deferred and all(r["status"] == "PASS" for r in results), "deferred": deferred,
            "summary": (f"Conformidade integral: PARCIAL ({', '.join(deferred)} DEFERRED; ver {SECRETS_EXCEPTION['finding']})"
                        if deferred else "Conformidade integral: OK" if all(r["status"] == "PASS" for r in results)
                        else "Conformidade integral: NÃO ATINGIDA (gates com FAIL ou BLOCKED)")}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def operational():
    """Carrega a instalação residente somente quando nenhum prefixo portável é informado."""
    try:
        import validate_foundation
    except ImportError as error:
        raise ValueError("Informe --toolchain-root com um prefixo portável verificado") from error
    return validate_foundation


def verified_tool(name, root, portable=None):
    if portable is not None:
        return portable.tool(name)
    if name == "terraform":
        return root / "tenv/Terraform/1.15.8/terraform"
    if name == "uv":
        return root / "bin/uv"
    if name == "gitleaks":
        record = json.loads((WORKSPACE / "governance/host-gitleaks-observed.json").read_text())
        path = Path(record["path"])
        if digest(path) != record["sha256"]:
            raise ValueError("Host Gitleaks continuity hash mismatch")
        return path
    # Uma futura instalação verificada deve registrar todo o prefixo isolado.
    receipt = WORKSPACE / "governance/quality-installed.json"
    if not receipt.exists():
        raise ValueError(f"{name}: no verified isolated installation receipt")
    data = json.loads(receipt.read_text())
    item = data["tools"][name]
    proposal = json.loads((WORKSPACE / "governance/quality-toolchain.proposed.json").read_text())
    if item["version"] != proposal["tools"][name]["version"]:
        raise ValueError(f"{name}: unapproved version")
    prefix = (WORKSPACE / "local/quality").resolve()
    path = Path(item["path"])
    if prefix not in path.resolve().parents:
        raise ValueError("Tool outside isolated quality prefix")
    files = data["files"]
    if str(path) not in files:
        raise ValueError("Executable omitted from integrity inventory")
    actual_files = {str(p) for p in prefix.rglob("*") if p.is_file()}
    if actual_files != set(files):
        raise ValueError("Incomplete quality installation inventory")
    for filename, sha256 in files.items():
        artifact = Path(filename)
        if prefix not in artifact.resolve().parents or digest(artifact) != sha256:
            raise ValueError(f"Quality tree integrity mismatch: {filename}")
    return path


def verified_checks():
    database = json.loads((WORKSPACE / "governance/trivy-checks.json").read_text())
    age = (datetime.now(UTC) - datetime.fromisoformat(database["acquired_at"])).total_seconds()
    if age < 0 or age > 7 * 86400:
        raise ValueError("Trivy checks exceed the seven-day freshness limit")
    prefix = WORKSPACE / "local/trivy-cache/policy"
    actual = {str(p) for p in prefix.rglob("*") if p.is_file()}
    if not actual or actual != set(database["files"]):
        raise ValueError("Missing or unexpected Trivy checks")
    for filename, sha in database["files"].items():
        path = Path(filename)
        if path.is_symlink() or prefix.resolve() not in path.resolve().parents or digest(path) != sha:
            raise ValueError("Trivy checks integrity mismatch")


def commands(project, policy_engine="opa", policy_input=None, policy_directory=None, tflint_config=None):
    policy_input = policy_input or project / "metadata.json"
    policy_directory = policy_directory or project / "policy"
    return {
        "terraform-fmt": ("terraform", ["fmt", "-check", "-recursive", str(project)]),
        "terraform-validate": ("terraform", [f"-chdir={project}", "validate", "-json"]),
        "terraform-lint": ("tflint", [f"--chdir={project}", "--config", str(tflint_config or WORKSPACE / "governance/tflint-builtin.hcl")]),
        "terraform-security": ("trivy", ["config", "--skip-check-update", "--format", "json", "--exit-code", "1", "--severity", "HIGH,CRITICAL", str(project)]),
        "policy": (("opa", ["eval", "--strict-builtin-errors", "--fail-defined", "--format", "json", "--data", str(policy_directory), "--input", str(policy_input), "data.main.deny[_]"])
                   if policy_engine == "opa" else ("conftest", ["test", str(policy_input), "--policy", str(policy_directory)])) ,
        "secrets": ("gitleaks", ["detect", "--no-git", "--source", str(project), "--redact", "--exit-code", "1"]),
        "python-format": ("ruff", ["format", "--check", "src", "tests"]),
        "python-lint": ("ruff", ["check", "src", "tests"]),
        "python-types": ("mypy", ["--strict", "src"]),
        "python-tests": ("pytest", ["-q", "tests"]),
        "dependency-lock": ("uv", ["lock", "--check", "--offline", "--no-python-downloads"]),
        "python-vulnerabilities": ("pip-audit", ["--format", "json", "--require-hashes", "--no-deps", "--disable-pip", "-r", "requirements-audit.txt"]),
        "documentation": ("terraform-docs", ["markdown", "table", "--output-file", "README.md", "--output-mode", "inject", "--output-check", "."]),
    }


def run(project, evidence, selected=None, portable=None, policy_engine="opa", policy_input=None, policy_directory=None, trusted_local_inputs=False):
    evidence.mkdir(parents=True, exist_ok=True)
    if portable is None:
        foundation = operational()
        root = Path(json.loads(foundation.REFERENCE.read_text())["root"])
        foundation.preflight(root, check_paths=False)
        env = foundation.environment(root)
    else:
        root = portable.prefix
        portable.verify()
        policy_engine = portable.receipt["policy_engine"]
        env = portable.environment()
    env.update({"TF_IN_AUTOMATION": "1", "TF_DATA_DIR": str(evidence / "terraform-data"),
                "PYTHONDONTWRITEBYTECODE": "1", "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
                "MYPY_CACHE_DIR": str(WORKSPACE / "local/mypy-cache"),
                "RUFF_CACHE_DIR": str(WORKSPACE / "local/ruff-cache"),
                "XDG_CACHE_HOME": str(WORKSPACE / "local/xdg-cache"),
                "XDG_DATA_HOME": str(WORKSPACE / "local/xdg-data"),
                "TRIVY_CACHE_DIR": str(WORKSPACE / "local/trivy-cache"),
                "TRIVY_DISABLE_TELEMETRY": "true",
                "TRIVY_SKIP_VERSION_CHECK": "true"})
    results = []
    if portable is not None:
        # Caches mutáveis ficam separados da árvore verificada da instalação.
        env.update(portable.environment())
    for name, (tool, args) in commands(project, policy_engine, policy_input, policy_directory, portable.prefix / "config/tflint.hcl" if portable is not None else None).items():
        if selected and name != selected:
            continue
        item = {"gate": name, "tool": tool}
        try:
            if name == "secrets":
                # Decidido antes de qualquer verificação ou execução do binário afetado.
                item.update(secrets_deferred({**os.environ, **env}))
                results.append(item)
                print(f"{name}: {item['status']}")
                continue
            binary = verified_tool(tool, root, portable)
            if portable is not None and tool in {"tflint", "trivy"}:
                acceptance = portable.require_local_risk_acceptance(trusted_inputs=trusted_local_inputs)
                if acceptance:
                    label = "rs001-local" if acceptance["decision"] == "RS-001" else "rb002-remote"
                    (evidence / f"{label}-assessment.json").write_text(json.dumps(acceptance, indent=2) + "\n")
            if name == "terraform-security":
                portable.verify_checks() if portable is not None else verified_checks()
            if name == "python-vulnerabilities":
                uv = verified_tool("uv", root, portable)
                export = subprocess.run([str(uv), "export", "--locked", "--offline", "--format", "requirements-txt", "--output-file", "requirements-audit.txt"],
                                        cwd=project, env=env, capture_output=True, text=True, timeout=60)
                if export.returncode:
                    raise ValueError("Cannot export locked dependency audit input")
            if name == "policy" and policy_engine == "opa":
                contract = subprocess.run([str(binary), "eval", "--strict-builtin-errors", "--fail", "--format", "json", "--data", str(policy_directory or project / "policy"), "is_set(data.main.deny) == true"], cwd=project, env=env, capture_output=True, text=True, timeout=30)
                (evidence / "policy-contract.log").write_text(contract.stdout + contract.stderr + f"\nEXIT_CODE={contract.returncode}\n")
                contract_data = json.loads(contract.stdout) if contract.returncode == 0 else {}
                contract_results = contract_data.get("result", [])
                contract_true = len(contract_results) == 1 and contract_results[0].get("expressions", [{}])[0].get("value") is True
                if contract.returncode or not contract_true:
                    raise ValueError("OPA policy contract undefined, invalid or not a set")
            result = subprocess.run([str(binary), *args], cwd=project, env=env, capture_output=True, text=True, timeout=120)
            (evidence / f"{name}.log").write_text(result.stdout + result.stderr + f"\nEXIT_CODE={result.returncode}\n")
            item.update(status="PASS" if result.returncode == 0 else "FAIL", exit_code=result.returncode)
            if name == "terraform-security" and result.returncode == 0:
                if "Falling back" in result.stderr or not json.loads(result.stdout).get("Results"):
                    item.update(status="BLOCKED", reason="Missing scanner coverage or fallback checks")
            if name == "python-vulnerabilities" and result.returncode == 0:
                dependencies = json.loads(result.stdout).get("dependencies", [])
                if not dependencies or any(d.get("skip_reason") for d in dependencies):
                    item.update(status="BLOCKED", reason="Incomplete advisory coverage")
        except (ValueError, OSError, KeyError, subprocess.TimeoutExpired, json.JSONDecodeError) as error:
            item.update(status="BLOCKED", reason=str(error), exit_code=None)
        results.append(item)
        print(f"{name}: {item['status']}")
    (evidence / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    summary = conformance(results)
    (evidence / "conformance.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    print(summary["summary"])
    return 1 if any(r["status"] == "FAIL" for r in results) else 3 if any(r["status"] == "BLOCKED" for r in results) else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=WORKSPACE / "validation/quality-project")
    parser.add_argument("--gate", choices=commands(Path(".")))
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--trusted-local-inputs", action="store_true", help="Declara o escopo de entradas ECEL locais avaliadas; nunca autoriza risco remoto")
    parser.add_argument("--policy-input", type=Path, help="Configuração JSON/YAML explícita ou Terraform plan JSON")
    parser.add_argument("--policy-dir", type=Path, help="Diretório Rego local que define main.deny como conjunto")
    parser.add_argument("--toolchain-root", type=Path, help="Prefixo portável verificado; não exige instalação operacional ECEL")
    parser.add_argument("--cache-dir", type=Path, help="Cache mutável do runtime portável, fora do prefixo")
    args = parser.parse_args()
    project = args.project.resolve()
    if not project.is_dir():
        parser.error("Project directory does not exist")
    evidence = args.evidence or WORKSPACE / "validation/evidence" / (datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ") + "-quality")
    try:
        portable = None
        if args.toolchain_root:
            from portable_quality import PortableToolchain
            portable = PortableToolchain(args.toolchain_root.resolve(), (args.cache_dir or WORKSPACE / "local/portable-runtime-cache").resolve())
        return run(project, evidence, args.gate, portable=portable, policy_input=args.policy_input.resolve() if args.policy_input else None, policy_directory=args.policy_dir.resolve() if args.policy_dir else None, trusted_local_inputs=args.trusted_local_inputs)
    except (OSError, ValueError, KeyError) as error:
        print(f"[FAIL] Integrity prerequisite: {error}", file=sys.stderr)
        return 3 if args.toolchain_root else 1


if __name__ == "__main__":
    sys.exit(main())

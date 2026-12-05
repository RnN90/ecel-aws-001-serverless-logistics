#!/usr/bin/env python3
"""Audita as ferramentas Go do perfil portável ativo, com cobertura e atualização explícitas.

A auditoria complementa os13gates funcionais. Findings nunca são ignorados.
"""
import argparse
from datetime import datetime, UTC
import json
from pathlib import Path
import subprocess
import sys
from portable_quality import PortableToolchain


def audit(prefix, cache, evidence, offline=False, database_cache=None, trusted_local_inputs=False):
    portable = PortableToolchain(prefix, cache)
    portable.verify()
    acceptance = portable.require_local_risk_acceptance(trusted_inputs=trusted_local_inputs)
    evidence.mkdir(parents=True, exist_ok=True)
    if acceptance and acceptance["decision"] != "RS-001":
        (evidence / "rb002-remote-assessment.json").write_text(json.dumps(acceptance, indent=2) + "\n")
    database = database_cache or cache / "vulnerability-db"
    command = [str(portable.tool("trivy")), "rootfs", "--cache-dir", str(database),
               "--skip-version-check", "--disable-telemetry", "--scanners", "vuln", "--pkg-types", "library",
               "--offline-scan", "--format", "json", "--exit-code", "1", str(prefix / "quality-bin")]
    if offline:
        metadata = json.loads((database / "db/metadata.json").read_text())
        if datetime.fromisoformat(metadata["NextUpdate"].replace("Z", "+00:00")) < datetime.now(UTC):
            raise ValueError("Vulnerability database has expired")
        command.insert(-1, "--skip-db-update")
    result = subprocess.run(command, capture_output=True, text=True, env=portable.environment(), timeout=(acceptance or {}).get("tool_timeout_seconds", 240))
    (evidence / "go-binary-audit.json").write_text(result.stdout)
    (evidence / "go-binary-audit.log").write_text(result.stderr + f"\nEXIT_CODE={result.returncode}\n")
    if result.returncode not in (0, 1):
        raise ValueError("Vulnerability scanner failed")
    data = json.loads(result.stdout)
    expected = {"tflint", "trivy", "terraform-docs", portable.receipt["policy_engine"]}
    scanned = {Path(item["Target"]).name for item in data.get("Results", [])}
    if scanned != expected:
        raise ValueError("Missing/unexpected Go binary scan coverage")
    metadata = json.loads((database / "db/metadata.json").read_text())
    if datetime.fromisoformat(metadata["NextUpdate"].replace("Z", "+00:00")) < datetime.now(UTC):
        raise ValueError("Vulnerability database expired during scan")
    (evidence / "vulnerability-db-metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    vulns = [v for item in data["Results"] for v in item.get("Vulnerabilities", [])]
    if result.returncode != 0 and not vulns:
        raise ValueError("Scanner returned nonzero without findings; not a clean audit")
    summary = {"status": "FINDINGS" if vulns else "PASS", "policy_engine": portable.receipt["policy_engine"],
               "coverage": sorted(scanned), "findings": len(vulns), "high": sum(v["Severity"] == "HIGH" for v in vulns),
               "critical": sum(v["Severity"] == "CRITICAL" for v in vulns), "suppressed": 0}
    (evidence / "security-results.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary))
    return 1 if vulns else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain-root", required=True, type=Path)
    parser.add_argument("--cache-dir", required=True, type=Path)
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--trusted-local-inputs", action="store_true")
    parser.add_argument("--database-cache", type=Path, help="Snapshot existente e explícito de advisories para validação offline")
    args = parser.parse_args()
    try:
        return audit(args.toolchain_root.resolve(), args.cache_dir.resolve(), args.evidence.resolve(), args.offline, args.database_cache.resolve() if args.database_cache else None, args.trusted_local_inputs)
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
        print("[BLOCKED] " + str(error), file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())

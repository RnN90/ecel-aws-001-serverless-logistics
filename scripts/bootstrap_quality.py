#!/usr/bin/env python3
"""Reproduz um prefixo isolado de Quality Gates Linux AMD64 com hashes oficiais revisados.

Exige Python do sistema>=3.11.8 com tarfile.data_filter, glibc e CA bundle.
Não usa caminhos operacionais ECEL, instalação global ou configuração do shell.
"""
import argparse
from datetime import datetime, UTC
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request
import zipfile

WORKSPACE = Path(__file__).resolve().parents[1]
MANIFEST = WORKSPACE / "governance/portable-toolchain.lock.json"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fetch(item, cache, offline=False):
    if not item["url"].startswith("https://"):
        raise ValueError("Only HTTPS artifact sources are permitted")
    directory = cache / item["sha256"]
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / item["filename"]
    metadata = directory / "acquired.json"
    if not target.exists():
        if offline:
            raise ValueError("Offline artifact missing: " + item["filename"])
        headers = {"User-Agent": "ECEL-pinned-bootstrap"}
        if urllib.parse.urlparse(item["url"]).hostname == "ghcr.io":
            # Token anônimo do registry público; nunca é gravado em arquivo ou log.
            with urllib.request.urlopen("https://ghcr.io/token?service=ghcr.io&scope=repository:aquasecurity/trivy-checks:pull", timeout=30) as response:
                token = json.load(response)["token"]
            headers["Authorization"] = "Bearer " + token
        request = urllib.request.Request(item["url"], headers=headers)
        with tempfile.NamedTemporaryFile(dir=directory, prefix=".download-", delete=False) as stream:
            temporary = Path(stream.name)
            try:
                with urllib.request.urlopen(request, timeout=120) as response:
                    shutil.copyfileobj(response, stream)
                stream.flush()
                if digest(temporary) != item["sha256"]:
                    raise ValueError("Downloaded artifact digest mismatch: " + item["filename"])
                os.replace(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)
        metadata.write_text(json.dumps({"acquired_at": datetime.now(UTC).isoformat(), "url": item["url"]}) + "\n")
    if target.is_symlink() or digest(target) != item["sha256"]:
        raise ValueError("Cached artifact digest mismatch: " + item["filename"])
    return target, json.loads(metadata.read_text())["acquired_at"]


def binary(archive, member, target):
    if member is None:
        shutil.copyfile(archive, target)
    elif archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive) as stream:
            target.write_bytes(stream.read(member))
    else:
        with tarfile.open(archive) as stream:
            item = stream.getmember(member)
            if not item.isfile():
                raise ValueError("Binary archive member is not a regular file")
            with stream.extractfile(item) as source, target.open("wb") as dest:
                shutil.copyfileobj(source, dest)
    target.chmod(0o755)


def extract(archive, target):
    if not hasattr(tarfile, "data_filter"):
        raise ValueError("Bootstrap Python lacks safe tarfile extraction filters")
    with tarfile.open(archive) as stream:
        stream.extractall(target, filter="data")


def process_environment(prefix, cache, manifest):
    # Sem credenciais cloud herdadas, overrides de package index ou Python path do usuário.
    runtime = prefix / manifest["runtime_path"]
    return {"PATH": "/usr/bin:/bin", "HOME": str(cache / "home"), "LANG": "C.UTF-8",
            "SSL_CERT_FILE": "/etc/ssl/certs/ca-certificates.crt",
            "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1",
            "UV_CACHE_DIR": str(cache / "uv"), "UV_PYTHON_DOWNLOADS": "never",
            "UV_PYTHON_INSTALL_DIR": str(prefix / "runtime"), "UV_MANAGED_PYTHON": "true",
            "UV_PYTHON": str(runtime / "bin/python3.13"),
            "XDG_CACHE_HOME": str(cache / "xdg"), "XDG_DATA_HOME": str(cache / "xdg-data"),
            "TRIVY_DISABLE_TELEMETRY": "true", "TRIVY_SKIP_VERSION_CHECK": "true",
            "OTEL_SDK_DISABLED": "true", "OTEL_TRACES_EXPORTER": "none",
            "OTEL_METRICS_EXPORTER": "none", "OTEL_LOGS_EXPORTER": "none"}


def bootstrap(prefix, cache, offline=False, policy_engine="opa"):
    if policy_engine != "opa":
        raise ValueError("Conftest is retired; operational/bootstrap backend must be OPA")
    if platform.system() != "Linux" or platform.machine() not in {"x86_64", "amd64"}:
        raise ValueError("Only Linux AMD64 is supported by this explicit manifest")
    manifest = json.loads(MANIFEST.read_text())
    requirements = WORKSPACE / "governance/quality-requirements.lock"
    if digest(requirements) != manifest["requirements_sha256"]:
        raise ValueError("Quality dependency lock digest mismatch")
    trusted_config = WORKSPACE / "governance/tflint-builtin.hcl"
    if digest(trusted_config) != manifest["tflint_config_sha256"]:
        raise ValueError("Trusted bundled-only TFLint configuration changed")
    if prefix.exists():
        raise ValueError("Prefix must be absent; existing installations are never overwritten")
    if prefix == cache or prefix in cache.parents or cache in prefix.parents:
        raise ValueError("Installation prefix and mutable cache must be disjoint")
    cache.mkdir(parents=True, exist_ok=True)
    tools = dict(manifest["tools"])
    if policy_engine == "opa":
        tools.pop("conftest")
        tools["opa"] = manifest["candidate_policy"]["opa"]
    wanted = {"python", "checks"} | {t["artifact"] for t in tools.values() if "artifact" in t}
    acquired = {key: fetch(manifest["artifacts"][key], cache, offline) for key in sorted(wanted)}
    wheels = [(item, fetch(item, cache, offline)[0]) for item in manifest["wheels"]]
    # Verifique a aquisição antes de permitir a execução de qualquer artefato baixado.
    prefix.mkdir(parents=True)
    (prefix / "bin").mkdir()
    (prefix / "quality-bin").mkdir()
    (prefix / "config").mkdir()
    shutil.copy2(trusted_config, prefix / "config/tflint.hcl")
    with tempfile.TemporaryDirectory(prefix="python-extract-", dir=cache) as temporary:
        extract(acquired["python"][0], Path(temporary))
        runtime = prefix / manifest["runtime_path"]
        runtime.parent.mkdir()
        shutil.move(str(Path(temporary) / "python"), runtime)
    for name, item in tools.items():
        if "artifact" in item:
            binary(acquired[item["artifact"]][0], item.get("member"), prefix / item["path"])
    env = process_environment(prefix, cache, manifest)
    (cache / "home").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="quality-wheels-", dir=cache) as temporary:
        for item, path in wheels:
            shutil.copyfile(path, Path(temporary) / item["filename"])
        command = [str(prefix / "bin/uv"), "pip", "install", "--python", str(runtime / "bin/python3.13"),
                   "--system", "--offline", "--no-index", "--find-links", temporary, "--require-hashes",
                   "--no-deps", "--only-binary", ":all:", "-r", str(requirements)]
        result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=180)
        (cache / "last-install.log").write_text(result.stdout + result.stderr)
        if result.returncode:
            raise ValueError("Isolated offline Python installation failed; see cache/last-install.log")
    for name, item in tools.items():
        if "module" in item:
            wrapper = '#!/bin/sh\nbase=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd) || exit 1\nexec "$base/' + manifest["runtime_path"] + '/bin/python3.13" -I -B -m ' + item["module"] + ' "$@"\n'
            (prefix / item["path"]).write_text(wrapper)
            (prefix / item["path"]).chmod(0o755)
    checks = prefix / "checks-cache/policy/content"
    checks.mkdir(parents=True)
    extract(acquired["checks"][0], checks)
    downloaded = acquired["checks"][1]
    (checks.parent / "metadata.json").write_text(json.dumps({"Digest": manifest["checks_oci_manifest_digest"], "DownloadedAt": downloaded, "MajorVersion": 2}) + "\n")
    versions = {}
    for name, item in tools.items():
        if name == "gitleaks":
            # Versão afetada (ECEL-FND-013): somente a integridade do artefato é verificada; o binário não é executado.
            versions[name] = {"version": item["version"], "path": item["path"], "observed": "not executed (ECEL-FND-013)"}
            continue
        args = ["version"] if name in {"trivy", "terraform-docs", "opa"} else ["--version"]
        result = subprocess.run([str(prefix / item["path"]), *args], env=env, capture_output=True, text=True, timeout=30)
        if result.returncode or item["version"] not in result.stdout + result.stderr:
            raise ValueError("Installed version validation failed: " + name)
        versions[name] = {"version": item["version"], "path": item["path"], "observed": result.stdout.strip()}
    files = {str(p.relative_to(prefix)): digest(p) for p in sorted(prefix.rglob("*")) if p.is_file()}
    for p in prefix.rglob("*"):
        if p.is_symlink() and prefix not in p.resolve().parents:
            raise ValueError("Installation symlink escapes isolated prefix")
    receipt = {"schema": 1, "manifest_sha256": digest(MANIFEST), "policy_engine": policy_engine,
               "candidate_substitution": policy_engine == "opa", "baseline_status": "1.0.0 candidate unchanged",
               "tools": versions, "files": files, "checks_acquired_at": downloaded,
               "runtime_path": manifest["runtime_path"], "runtime_python": manifest["runtime_python"]}
    (prefix / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", type=Path, required=True)
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--policy-engine", choices=["opa"], default="opa")
    args = parser.parse_args()
    try:
        receipt = bootstrap(args.prefix.resolve(), args.cache_dir.resolve(), args.offline, args.policy_engine)
        print(json.dumps({"prefix": str(args.prefix.resolve()), "tools": len(receipt["tools"]), "files": len(receipt["files"]), "policy_engine": receipt["policy_engine"]}))
        return 0
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
        print("[BLOCKED] " + str(error), file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())

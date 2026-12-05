"""Adapter da instalação portável para o runner compartilhado de13gates."""
from datetime import datetime, UTC
import json
from pathlib import Path
from bootstrap_quality import MANIFEST, digest, process_environment


class PortableToolchain:
    def __init__(self, prefix, cache):
        self.prefix = Path(prefix).resolve()
        self.cache = Path(cache).resolve()
        if self.prefix == self.cache or self.prefix in self.cache.parents or self.cache in self.prefix.parents:
            raise ValueError("Mutable cache and isolated installation must be disjoint")
        self.receipt = json.loads((self.prefix / "receipt.json").read_text())
        self.manifest = json.loads(MANIFEST.read_text())

    def verify(self):
        if self.receipt["manifest_sha256"] != digest(MANIFEST):
            raise ValueError("Portable manifest does not match installation receipt")
        actual = {str(p.relative_to(self.prefix)) for p in self.prefix.rglob("*") if p.is_file() and p != self.prefix / "receipt.json"}
        if actual != set(self.receipt["files"]):
            raise ValueError("Portable installation inventory incomplete or changed")
        for name, sha in self.receipt["files"].items():
            path = self.prefix / name
            if self.prefix not in path.resolve().parents or digest(path) != sha:
                raise ValueError("Portable installation integrity mismatch: " + name)
        for path in self.prefix.rglob("*"):
            if path.is_symlink() and self.prefix not in path.resolve().parents:
                raise ValueError("Portable directory symlink escapes installation")
        if digest(self.prefix / "config/tflint.hcl") != self.manifest["tflint_config_sha256"]:
            raise ValueError("Trusted bundled-only TFLint configuration mismatch")
        expected = dict(self.manifest["tools"])
        engine = self.receipt["policy_engine"]
        if engine == "opa":
            expected.pop("conftest")
            expected["opa"] = self.manifest["candidate_policy"]["opa"]
        elif engine != "conftest":
            raise ValueError("Unsupported policy engine")
        if set(expected) != set(self.receipt["tools"]):
            raise ValueError("Portable tool inventory incomplete")
        for name, item in expected.items():
            if item["path"] not in self.receipt["files"]:
                raise ValueError("Portable executable omitted from inventory: " + name)
            if any(self.receipt["tools"][name][k] != item[k] for k in ("version", "path")):
                raise ValueError("Portable tool version/path mismatch: " + name)

    def tool(self, name):
        return self.prefix / self.receipt["tools"][name]["path"]

    def verify_checks(self):
        age = (datetime.now(UTC) - datetime.fromisoformat(self.receipt["checks_acquired_at"])).total_seconds()
        if age < 0 or age > 7 * 86400:
            raise ValueError("Portable Trivy checks exceed freshness limit")
        if not (self.prefix / "checks-cache/policy/content").is_dir():
            raise ValueError("Portable Trivy checks missing")

    def require_local_risk_acceptance(self, *, trusted_inputs=False):
        import os
        if os.environ.get("GITHUB_ACTIONS", "").lower() == "true":
            # O aceite local RS-001 nunca é reutilizado no runner; só o guard remoto temporário decide.
            from rb002_guard import check as remote
            return remote(self.receipt["tools"], self.environment(), os.environ)
        item = self.receipt.get("local_risk_acceptance")
        if item is None:
            return None  # Artefatos portáveis novos não levam o aceite local para CI remoto.
        from rs001_guard import check
        path = self.prefix / item["path"]
        if digest(path) != item["sha256"]:
            raise ValueError("RS-001 record integrity mismatch")
        return check(json.loads(path.read_text()), self.receipt["tools"], self.environment(), trusted_inputs=trusted_inputs)

    def environment(self):
        env = process_environment(self.prefix, self.cache, self.manifest)
        env.update({"TRIVY_CACHE_DIR": str(self.prefix / "checks-cache"),
                    "MYPY_CACHE_DIR": str(self.cache / "mypy"), "RUFF_CACHE_DIR": str(self.cache / "ruff"),
                    "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "TF_IN_AUTOMATION": "1"})
        return env

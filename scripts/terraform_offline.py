"""Validação isolada sem backend ou registry remoto.

Módulos Git fixados por SHA são adquiridos antes, numa etapa separada (`make terraform-modules` ou o passo de
aquisição do CI: `terraform get`). Aqui eles só são conferidos e usados: `init -get=false`, sem rede.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "terraform/environments/lab"
GIT_REF = re.compile(
    r"^git::https://github\.com/RnN90/ecel-modules\.git//[^?]+\?ref=([0-9a-f]{40})$"
)


def acquired_modules(lab: Path = LAB) -> dict[str, Path]:
    """Módulos Git do manifest de `terraform get`, conferidos sem rede: clone no commit exato do `ref` e sem
    alteração local. Retorna o diretório de cada módulo remoto pela key; qualquer divergência recusa."""
    manifest = lab / ".terraform/modules/modules.json"
    if not manifest.is_file():
        raise SystemExit(
            "Módulos remotos não adquiridos: execute `make terraform-modules` antes."
        )
    remote = {}
    for item in json.loads(manifest.read_text())["Modules"]:
        source = item["Source"]
        if not source.startswith("git::"):
            continue
        match = GIT_REF.fullmatch(source)
        if not match:
            raise SystemExit(
                "Fonte de módulo fora do catálogo ou sem SHA completo: " + source
            )
        clone = lab / ".terraform/modules" / item["Key"]
        git = ["git", "-C", str(clone)]
        head = subprocess.run(
            [*git, "rev-parse", "HEAD"], check=False, capture_output=True, text=True
        )
        dirty = subprocess.run(
            [*git, "status", "--porcelain"], check=False, capture_output=True, text=True
        )
        if head.returncode or head.stdout.strip() != match.group(1):
            raise SystemExit(
                f"Módulo {item['Key']} adquirido em commit diferente do ref fixado."
            )
        if dirty.returncode or dirty.stdout.strip():
            raise SystemExit(f"Módulo {item['Key']} adquirido com alterações locais.")
        remote[item["Key"]] = lab / item["Dir"]
    return remote


def main(terraform: Path, mirror: Path) -> None:
    provider = mirror / "registry.terraform.io/hashicorp/aws"
    # Layout desempacotado (plugin cache local) ou empacotado (terraform providers mirror, no CI).
    unpacked = (provider / "6.73.0").is_dir()
    packed = (provider / "terraform-provider-aws_6.73.0_linux_amd64.zip").is_file()
    if not (unpacked or packed):
        raise SystemExit(
            "Informe PROVIDER_MIRROR com o provider AWS fixado e disponível offline."
        )
    cwd = LAB
    acquired_modules(cwd)
    with tempfile.TemporaryDirectory(prefix="ecel-aws001-") as work:
        # Manifest da aquisição no data dir isolado: o init usa os módulos já obtidos e não instala nada.
        (Path(work) / "data/modules").mkdir(parents=True)
        shutil.copy2(
            cwd / ".terraform/modules/modules.json", Path(work) / "data/modules"
        )
        config = Path(work) / "terraform.rc"
        config.write_text(
            "disable_checkpoint = true\nprovider_installation {\n filesystem_mirror {\n"
            f"  path = {json.dumps(str(mirror.resolve()))}\n"
            '  include = ["registry.terraform.io/hashicorp/aws"]\n }\n}\n'
        )
        environment = {
            "HOME": work,
            "PATH": os.defpath,
            "TF_CLI_CONFIG_FILE": str(config),
            "TF_DATA_DIR": str(Path(work) / "data"),
            "TF_IN_AUTOMATION": "1",
            "CHECKPOINT_DISABLE": "1",
            "AWS_EC2_METADATA_DISABLED": "true",
        }
        for args in [
            ["fmt", "-check", "-recursive", str(ROOT / "terraform")],
            [
                "init",
                "-backend=false",
                "-input=false",
                "-lockfile=readonly",
                "-get=false",
            ],
            ["validate"],
            ["test", "-no-color"],
        ]:
            subprocess.run(
                [str(terraform.resolve()), *args], cwd=cwd, env=environment, check=True
            )


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))

"""Validação isolada sem backend ou registry remoto."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(terraform: Path, mirror: Path) -> None:
    provider = mirror / "registry.terraform.io/hashicorp/aws"
    # Layout desempacotado (plugin cache local) ou empacotado (terraform providers mirror, no CI).
    unpacked = (provider / "6.73.0").is_dir()
    packed = (provider / "terraform-provider-aws_6.73.0_linux_amd64.zip").is_file()
    if not (unpacked or packed):
        raise SystemExit(
            "Informe PROVIDER_MIRROR com o provider AWS fixado e disponível offline."
        )
    cwd = ROOT / "terraform/environments/lab"
    with tempfile.TemporaryDirectory(prefix="ecel-aws001-") as work:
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
            ["init", "-backend=false", "-input=false", "-lockfile=readonly"],
            ["validate"],
            ["test", "-no-color"],
        ]:
            subprocess.run(
                [str(terraform.resolve()), *args], cwd=cwd, env=environment, check=True
            )


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))

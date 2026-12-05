"""Validação isolada sem backend ou registry remoto.

Módulos Git fixados por SHA são adquiridos antes, numa etapa separada (`make terraform-modules` ou o passo de
aquisição do CI: `terraform get`). Aqui eles só são conferidos e usados: `init -get=false`, sem rede.
"""

import hashlib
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
    r"^git::https://github\.com/RnN90/ecel-modules\.git//([^?]+)\?ref=([0-9a-f]{40})$"
)
MODULE_BLOCK = re.compile(
    r'^module "([A-Za-z0-9_-]+)" \{\n(.*?)^\}', re.MULTILINE | re.DOTALL
)
SOURCE = re.compile(r'^\s+source\s*=\s*"([^"]+)"', re.MULTILINE)


def declared_modules(lab: Path = LAB) -> dict[str, str]:
    """Chamadas `module` do root (formatado pelo `terraform fmt`) e o source declarado de cada uma."""
    declared = {}
    for path in sorted(lab.glob("*.tf")):
        for name, body in MODULE_BLOCK.findall(path.read_text()):
            source = SOURCE.search(body)
            if source is None:
                raise SystemExit(f"Módulo {name} sem source em {path.name}.")
            declared[name] = source.group(1)
    return declared


def acquired_modules(lab: Path = LAB, *, reference: bool = False) -> dict[str, Path]:
    """Todos os módulos remotos do root, conferidos sem rede contra o manifest de `terraform get`.

    Para cada chamada com source Git declarada no HCL: a entrada do manifest tem a mesma key e o mesmo
    source, o diretório é `.terraform/modules/<key>/<subdiretório do source>`, o clone está no commit exato
    do `ref` e sem alteração local. Fonte fora do catálogo ou sem SHA completo, módulo não declarado no
    manifest ou entrada Git do manifest sem chamada no HCL recusam. Retorna o diretório consumido por key;
    com `reference`, o mesmo subdiretório no clone Git verificado do pacote, que mantém os arquivos ocultos
    (por exemplo o lockfile do catálogo) que o `terraform get` não copia para as demais keys.
    """
    manifest = lab / ".terraform/modules/modules.json"
    if not manifest.is_file():
        raise SystemExit(
            "Módulos remotos não adquiridos: execute `make terraform-modules` antes."
        )
    declared = {
        name: source
        for name, source in declared_modules(lab).items()
        if not source.startswith(("./", "../"))
    }
    entries = {
        item["Key"]: item
        for item in json.loads(manifest.read_text())["Modules"]
        if item["Source"].startswith("git::")
    }
    if set(entries) - set(declared):
        raise SystemExit(
            "Manifest com módulos Git não declarados no root: "
            + ", ".join(sorted(set(entries) - set(declared)))
        )
    remote = {}
    packages: dict[str, list[str]] = {}
    for key, source in sorted(declared.items()):
        match = GIT_REF.fullmatch(source)
        if not match:
            raise SystemExit(
                f"Módulo {key}: fonte fora do catálogo ou sem SHA completo: {source}"
            )
        item = entries.get(key)
        if item is None or item["Source"] != source:
            raise SystemExit(
                f"Módulo {key} ausente do manifest ou adquirido de outra fonte: execute `make terraform-modules`."
            )
        expected = f".terraform/modules/{key}/{match.group(1)}"
        if item["Dir"] != expected or not (lab / expected).is_dir():
            raise SystemExit(f"Módulo {key}: diretório adquirido diverge do source.")
        packages.setdefault(
            source.split("//")[0] + "?ref=" + match.group(2), []
        ).append(key)
        remote[key] = lab / expected
    modules = lab / ".terraform/modules"
    for package, keys in packages.items():
        clone = verify_package(
            lab / ".terraform/modules", package.rsplit("=", 1)[1], keys
        )
        if reference:
            for key in keys:
                remote[key] = modules / clone / remote[key].relative_to(modules / key)
    return remote


def tree(directory: Path) -> dict[str, str]:
    return {
        path.relative_to(directory).as_posix(): hashlib.sha256(
            path.read_bytes()
        ).hexdigest()
        for path in sorted(directory.rglob("*"))
        # O terraform get não copia entradas ocultas (.git, .github, lockfiles do catálogo) para as cópias.
        if path.is_file()
        and not any(part.startswith(".") for part in path.relative_to(directory).parts)
    }


def verify_package(modules: Path, sha: str, keys: list[str]) -> str:
    """O `terraform get` clona cada pacote (repositório + ref) uma vez e copia o conteúdo, sem `.git`, para
    as demais keys. Exige exatamente um clone no commit do ref e sem alteração, e cópias idênticas a ele."""
    clones = [key for key in keys if (modules / key / ".git").exists()]
    if len(clones) != 1:
        raise SystemExit(
            f"Pacote {sha}: esperado um clone Git entre {', '.join(keys)}."
        )
    git = ["git", "-C", str(modules / clones[0])]
    head = subprocess.run(
        [*git, "rev-parse", "HEAD"], check=False, capture_output=True, text=True
    )
    dirty = subprocess.run(
        [*git, "status", "--porcelain", "--ignored"],
        check=False,
        capture_output=True,
        text=True,
    )
    if head.returncode or head.stdout.strip() != sha:
        raise SystemExit(
            f"Módulo {clones[0]} adquirido em commit diferente do ref fixado."
        )
    if dirty.returncode or dirty.stdout.strip():
        raise SystemExit(f"Módulo {clones[0]} adquirido com alterações locais.")
    reference = tree(modules / clones[0])
    for key in keys:
        if key != clones[0] and tree(modules / key) != reference:
            raise SystemExit(f"Módulo {key} difere do clone verificado no ref fixado.")
    return clones[0]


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

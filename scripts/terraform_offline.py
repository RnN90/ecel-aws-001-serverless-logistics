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

    O manifest tem exatamente a entrada do root e uma entrada por chamada `module` do HCL, sem keys duplicadas,
    com o mesmo source; para source Git, a fonte é o catálogo com SHA completo e o diretório é
    `.terraform/modules/<key>/<subdiretório do source>`. `.terraform/modules` contém só o manifest e esses
    diretórios. O conteúdo de cada pacote é conferido contra a árvore do commit fixado (`verify_package`).
    Retorna o diretório consumido por key; com `reference`, o mesmo subdiretório no clone Git verificado do
    pacote, que mantém os arquivos ocultos (por exemplo o lockfile do catálogo) que o `terraform get` não copia.
    """
    modules = lab / ".terraform/modules"
    manifest = modules / "modules.json"
    if not manifest.is_file() or manifest.is_symlink():
        raise SystemExit(
            "Módulos remotos não adquiridos: execute `make terraform-modules` antes."
        )
    declared = declared_modules(lab)
    items = json.loads(manifest.read_text())["Modules"]
    keys = [item["Key"] for item in items]
    if len(keys) != len(set(keys)):
        raise SystemExit("Manifest com keys duplicadas.")
    entries = {item["Key"]: item for item in items}
    if entries.pop("", None) != {"Key": "", "Source": "", "Dir": "."}:
        raise SystemExit(
            "Manifest sem a entrada do root ou com entrada do root divergente."
        )
    if set(entries) != set(declared):
        raise SystemExit(
            "Manifest diverge das chamadas `module` do root: "
            + ", ".join(sorted(set(entries) ^ set(declared)))
        )
    remote = {}
    packages: dict[str, list[tuple[str, str]]] = {}
    for key, source in sorted(declared.items()):
        item = entries[key]
        if item["Source"] != source:
            raise SystemExit(
                f"Módulo {key} adquirido de outra fonte: execute `make terraform-modules`."
            )
        if source.startswith(("./", "../")):
            continue
        match = GIT_REF.fullmatch(source)
        if not match:
            raise SystemExit(
                f"Módulo {key}: fonte fora do catálogo ou sem SHA completo: {source}"
            )
        subdirectory = match.group(1)
        expected = f".terraform/modules/{key}/{subdirectory}"
        if item["Dir"] != expected:
            raise SystemExit(f"Módulo {key}: diretório adquirido diverge do source.")
        packages.setdefault(match.group(2), []).append((key, subdirectory))
        remote[key] = lab / expected
    found = {path.name for path in modules.iterdir()}
    if found != {"modules.json", *remote}:
        raise SystemExit(
            "Entradas inesperadas ou ausentes em .terraform/modules: "
            + ", ".join(sorted(found ^ {"modules.json", *remote}))
        )
    for sha, calls in packages.items():
        clone = verify_package(modules, sha, calls)
        if reference:
            for key, subdirectory in calls:
                remote[key] = modules / clone / subdirectory
    return remote


def git(clone: Path, *args: str) -> str:
    """Git só leitura no clone, sem hooks nem fsmonitor configuráveis pelo próprio diretório."""
    result = subprocess.run(
        [
            "git",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "core.hooksPath=/dev/null",
            "-C",
            str(clone),
            *args,
        ],
        check=False,
        capture_output=True,
    )
    if result.returncode:
        raise SystemExit(f"Clone {clone.name}: git {args[0]} falhou.")
    return result.stdout.decode()


def blob(path: Path) -> str:
    """Identificador Git (SHA-1 de blob) do conteúdo, comparável ao `git ls-tree` do commit fixado."""
    data = path.read_bytes()
    return hashlib.sha1(
        b"blob %d\0" % len(data) + data, usedforsecurity=False
    ).hexdigest()


def committed(clone: Path) -> dict[str, str]:
    """Arquivos do commit do clone: caminho → blob. Symlinks e submódulos no catálogo são recusados."""
    files = {}
    for line in git(clone, "ls-tree", "-r", "-z", "--full-tree", "HEAD").split("\0"):
        if not line:
            continue
        meta, path = line.split("\t", 1)
        mode, kind, digest = meta.split()
        if kind != "blob" or mode not in {"100644", "100755"}:
            raise SystemExit(
                f"Clone {clone.name}: entrada não prevista no commit ({mode} {path})."
            )
        files[path] = digest
    return files


def with_directories(files: dict[str, str]) -> dict[str, str]:
    """Acrescenta os diretórios implicados pelos arquivos, para recusar diretórios a mais."""
    directories = {
        "/".join(path.split("/")[:end]) + "/": "tree"
        for path in files
        for end in range(1, path.count("/") + 1)
    }
    return {**files, **directories}


def tree(directory: Path, *, skip: str | None = None) -> dict[str, str]:
    """Entradas do diretório: arquivo → blob, `diretório/` → tree. Symlinks e outros tipos são recusados."""
    files = {}
    for path in sorted(directory.rglob("*")):
        relative = path.relative_to(directory)
        if relative.parts[0] == skip:
            continue
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise SystemExit(
                f"Entrada não prevista em {directory.name}: {relative.as_posix()}"
            )
        files[relative.as_posix() + "/" if path.is_dir() else relative.as_posix()] = (
            "tree" if path.is_dir() else blob(path)
        )
    return files


def verify_package(modules: Path, sha: str, calls: list[tuple[str, str]]) -> str:
    """Confere o pacote (catálogo + SHA) contra a árvore do commit aprovado, conforme a aquisição nativa.

    O `terraform get` clona o pacote uma vez, em uma das keys, e copia o conteúdo para as demais sem as
    entradas ocultas (`.git`, `.github`, lockfiles). Exige exatamente um clone, em diretório real, com HEAD no
    SHA fixado e conteúdo igual ao do commit (só `.git` a mais). Cada cópia tem exatamente os arquivos não
    ocultos do commit, com o mesmo conteúdo; o subdiretório consumido existe no commit. Essa é a única
    diferença tolerada: arquivos adicionais, ocultos ou não, symlinks e conteúdo divergente recusam.
    """
    keys = [key for key, _ in calls]
    for key in keys:
        if (modules / key).is_symlink() or not (modules / key).is_dir():
            raise SystemExit(
                f"Módulo {key}: diretório adquirido não é um diretório real."
            )
    clones = [key for key in keys if (modules / key / ".git").exists()]
    if len(clones) != 1:
        raise SystemExit(
            f"Pacote {sha}: esperado um clone Git entre {', '.join(keys)}."
        )
    clone = modules / clones[0]
    if (clone / ".git").is_symlink() or not (clone / ".git").is_dir():
        raise SystemExit(f"Módulo {clones[0]}: .git não é um diretório real.")
    if git(clone, "rev-parse", "HEAD").strip() != sha:
        raise SystemExit(
            f"Módulo {clones[0]} adquirido em commit diferente do ref fixado."
        )
    if git(
        clone, "status", "--porcelain", "--ignored", "--untracked-files=all"
    ).strip():
        raise SystemExit(f"Módulo {clones[0]} adquirido com alterações locais.")
    expected = with_directories(committed(clone))
    if tree(clone, skip=".git") != expected:
        raise SystemExit(f"Módulo {clones[0]} difere do commit fixado.")
    visible = {
        path: digest
        for path, digest in expected.items()
        if not any(part.startswith(".") for part in path.rstrip("/").split("/"))
    }
    for key, subdirectory in calls:
        if not any(path.startswith(subdirectory + "/") for path in visible):
            raise SystemExit(
                f"Módulo {key}: subdiretório {subdirectory} ausente do commit fixado."
            )
        if key != clones[0] and tree(modules / key) != visible:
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

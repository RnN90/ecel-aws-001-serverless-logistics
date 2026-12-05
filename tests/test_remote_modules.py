"""Verificação offline dos módulos remotos: só a diferença da aquisição nativa (cópias sem entradas ocultas)
é tolerada. Repositório Git local sintético, sem rede: reproduz o layout de `terraform get`."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from terraform_offline import acquired_modules

CATALOG = "git::https://github.com/RnN90/ecel-modules.git"
GIT = [
    "git",
    "-c",
    "user.name=test",
    "-c",
    "user.email=test@example.invalid",
    "-c",
    "init.defaultBranch=main",
]


def run(*args: str, cwd: Path) -> str:
    return subprocess.run(
        [*GIT, *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def acquisition(tmp_path: Path) -> tuple[Path, str]:
    """Catálogo com dois módulos e arquivos ocultos; root com três chamadas, uma delas repetindo o módulo."""
    catalog = tmp_path / "catalog"
    for name in ("alpha", "beta"):
        (catalog / f"modules/x/{name}/tests").mkdir(parents=True)
        (catalog / f"modules/x/{name}/main.tf").write_text(
            f'output "name" {{ value = "{name}" }}\n'
        )
        (catalog / f"modules/x/{name}/tests/contract.tftest.hcl").write_text(
            "# contract\n"
        )
        (catalog / f"modules/x/{name}/.terraform.lock.hcl").write_text("# lock\n")
    (catalog / ".github/workflows").mkdir(parents=True)
    (catalog / ".github/workflows/ci.yml").write_text("on: push\n")
    (catalog / ".gitignore").write_text(".terraform/\n")
    run("init", "-q", cwd=catalog)
    run("add", "-A", cwd=catalog)
    run("commit", "-qm", "v0", cwd=catalog)
    sha = run("rev-parse", "HEAD", cwd=catalog)
    lab = tmp_path / "lab"
    modules = lab / ".terraform/modules"
    modules.mkdir(parents=True)
    calls = {"first": "alpha", "second": "alpha", "third": "beta"}
    shutil.copytree(catalog, modules / "first", symlinks=True)
    for key in ("second", "third"):
        shutil.copytree(
            catalog,
            modules / key,
            ignore=lambda _, names: [n for n in names if n.startswith(".")],
        )
    (lab / "main.tf").write_text(
        "".join(
            f'module "{key}" {{\n  source = "{CATALOG}//modules/x/{name}?ref={sha}"\n}}\n\n'
            for key, name in calls.items()
        )
    )
    manifest = [{"Key": "", "Source": "", "Dir": "."}] + [
        {
            "Key": key,
            "Source": f"{CATALOG}//modules/x/{name}?ref={sha}",
            "Dir": f".terraform/modules/{key}/modules/x/{name}",
        }
        for key, name in calls.items()
    ]
    (modules / "modules.json").write_text(json.dumps({"Modules": manifest}))
    return lab, sha


def manifest(lab: Path) -> list[dict[str, str]]:
    return json.loads((lab / ".terraform/modules/modules.json").read_text())["Modules"]


def write_manifest(lab: Path, items: list[dict[str, str]]) -> None:
    (lab / ".terraform/modules/modules.json").write_text(json.dumps({"Modules": items}))


def refused(lab: Path, message: str) -> None:
    with pytest.raises(SystemExit, match=message):
        acquired_modules(lab)


def test_native_acquisition_is_accepted(acquisition: tuple[Path, str]) -> None:
    lab, _ = acquisition
    modules = lab / ".terraform/modules"
    assert acquired_modules(lab) == {
        "first": modules / "first/modules/x/alpha",
        "second": modules / "second/modules/x/alpha",
        "third": modules / "third/modules/x/beta",
    }
    reference = acquired_modules(lab, reference=True)
    assert reference["third"] == modules / "first/modules/x/beta"
    assert (reference["second"] / ".terraform.lock.hcl").is_file()


@pytest.mark.parametrize(
    ("relative", "content"),
    [
        ("second/modules/x/alpha/extra.tf", 'output "extra" { value = 1 }\n'),
        ("third/modules/x/beta/.hidden.tf", 'output "hidden" { value = 1 }\n'),
        ("second/.terraform.lock.hcl", "# não copiado pela aquisição nativa\n"),
        ("third/modules/x/beta/main.tf", 'output "name" { value = "other" }\n'),
        ("first/modules/x/beta/extra.tf", 'output "extra" { value = 1 }\n'),
        ("first/modules/x/alpha/.terraform.lock.hcl", "# alterado\n"),
    ],
)
def test_added_or_altered_files_are_refused(
    acquisition: tuple[Path, str], relative: str, content: str
) -> None:
    lab, _ = acquisition
    (lab / ".terraform/modules" / relative).write_text(content)
    refused(lab, "alterações locais|difere")


def test_removed_file_and_extra_directory_in_copy_are_refused(
    acquisition: tuple[Path, str],
) -> None:
    lab, _ = acquisition
    modules = lab / ".terraform/modules"
    (modules / "third/modules/x/beta/tests/contract.tftest.hcl").unlink()
    refused(lab, "difere")
    shutil.copy(
        modules / "first/modules/x/beta/tests/contract.tftest.hcl",
        modules / "third/modules/x/beta/tests/",
    )
    acquired_modules(lab)
    (modules / "second/modules/x/alpha/vendor").mkdir()
    refused(lab, "difere")


def test_ignored_file_in_clone_is_refused(acquisition: tuple[Path, str]) -> None:
    lab, _ = acquisition
    (lab / ".terraform/modules/first/.terraform").mkdir()
    (lab / ".terraform/modules/first/.terraform/x.tf").write_text(
        "# ignorado pelo .gitignore\n"
    )
    refused(lab, "alterações locais")


@pytest.mark.parametrize(
    "target", ["second/modules/x/alpha/link.tf", "first/modules/x/beta/link.tf"]
)
def test_symlinks_are_refused(acquisition: tuple[Path, str], target: str) -> None:
    lab, _ = acquisition
    os.symlink("main.tf", lab / ".terraform/modules" / target)
    refused(lab, "alterações locais|Entrada não prevista")


def test_symlinked_module_directory_is_refused(acquisition: tuple[Path, str]) -> None:
    lab, _ = acquisition
    modules = lab / ".terraform/modules"
    shutil.move(modules / "third", lab / "elsewhere")
    os.symlink(lab / "elsewhere", modules / "third")
    refused(lab, "não é um diretório real")


def test_clone_at_another_commit_is_refused(acquisition: tuple[Path, str]) -> None:
    lab, _ = acquisition
    clone = lab / ".terraform/modules/first"
    run("commit", "-q", "--allow-empty", "-m", "outro", cwd=clone)
    refused(lab, "commit diferente")


def test_tracked_symlink_in_catalog_commit_is_refused(
    acquisition: tuple[Path, str],
) -> None:
    lab, sha = acquisition
    clone = lab / ".terraform/modules/first"
    os.symlink("main.tf", clone / "modules/x/alpha/link.tf")
    run("add", "-A", cwd=clone)
    run("commit", "-qm", "link", cwd=clone)
    items = manifest(lab)
    new = run("rev-parse", "HEAD", cwd=clone)
    for item in items:
        item["Source"] = item["Source"].replace(sha, new)
    write_manifest(lab, items)
    (lab / "main.tf").write_text((lab / "main.tf").read_text().replace(sha, new))
    refused(lab, "entrada não prevista no commit")


def test_two_clones_or_no_clone_are_refused(acquisition: tuple[Path, str]) -> None:
    lab, _ = acquisition
    modules = lab / ".terraform/modules"
    shutil.copytree(modules / "first/.git", modules / "second/.git")
    refused(lab, "esperado um clone")
    shutil.rmtree(modules / "second/.git")
    shutil.rmtree(modules / "first/.git")
    refused(lab, "esperado um clone")


def test_duplicate_manifest_entry_is_refused(acquisition: tuple[Path, str]) -> None:
    lab, _ = acquisition
    items = manifest(lab)
    write_manifest(lab, [*items, items[1]])
    refused(lab, "duplicadas")


def test_unexpected_or_missing_manifest_entries_are_refused(
    acquisition: tuple[Path, str],
) -> None:
    lab, _ = acquisition
    items = manifest(lab)
    write_manifest(lab, [*items, {"Key": "local", "Source": "./local", "Dir": "local"}])
    refused(lab, "diverge das chamadas")
    write_manifest(lab, [item for item in items if item["Key"] != "third"])
    refused(lab, "diverge das chamadas")
    write_manifest(lab, [item for item in items if item["Key"] != ""])
    refused(lab, "entrada do root")


def test_divergent_source_and_directory_are_refused(
    acquisition: tuple[Path, str],
) -> None:
    lab, _ = acquisition
    items = manifest(lab)
    items[3]["Source"] = items[3]["Source"].replace("beta", "alpha")
    write_manifest(lab, items)
    refused(lab, "outra fonte")
    items = manifest(lab)
    items[3]["Source"] = items[1]["Source"].replace("alpha", "beta")
    items[3]["Dir"] = ".terraform/modules/first/modules/x/beta"
    write_manifest(lab, items)
    refused(lab, "diretório adquirido diverge")


def test_unpinned_or_foreign_source_is_refused(acquisition: tuple[Path, str]) -> None:
    lab, sha = acquisition
    for source in (
        f"{CATALOG}//modules/x/beta?ref=main",
        f"git::https://example.invalid/m.git//x?ref={sha}",
    ):
        text = (lab / "main.tf").read_text()
        current = text.split('source = "')[3].split('"')[0]
        (lab / "main.tf").write_text(text.replace(current, source))
        items = manifest(lab)
        items[3]["Source"] = source
        write_manifest(lab, items)
        refused(lab, "fora do catálogo ou sem SHA completo")


def test_unexpected_directory_in_modules_is_refused(
    acquisition: tuple[Path, str],
) -> None:
    lab, _ = acquisition
    shutil.copytree(lab / ".terraform/modules/third", lab / ".terraform/modules/stale")
    refused(lab, "Entradas inesperadas")


def test_missing_acquisition_is_refused(acquisition: tuple[Path, str]) -> None:
    lab, _ = acquisition
    (lab / ".terraform/modules/modules.json").unlink()
    refused(lab, "não adquiridos")

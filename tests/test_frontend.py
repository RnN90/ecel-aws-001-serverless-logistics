"""Artifact do frontend: procedência, integridade e aceite do site publicado."""

import json
import stat
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import frontend
from pipeline import Refused

ENV = {
    "GITHUB_REPOSITORY": "RnN90/lab",
    "GITHUB_REPOSITORY_ID": "1",
    "GITHUB_SHA": "a" * 40,
    "GITHUB_WORKFLOW_REF": "RnN90/lab/.github/workflows/deploy.yml@refs/heads/main",
    "GITHUB_RUN_ID": "42",
}
INDEX = b"<meta content=\"connect-src 'self'\">"
FILES = {"index.html": INDEX, "favicon.svg": b"<svg/>", "assets/index-a_1.js": b"js"}


def build(tmp_path: Path) -> tuple[Path, str]:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    for name, data in FILES.items():
        (dist / name).write_bytes(data)
    return tmp_path / "artifact", frontend.pack(dist, tmp_path / "artifact", ENV)


def test_artifact_of_this_run_is_extracted_identical(tmp_path: Path) -> None:
    source, sha = build(tmp_path)
    frontend.unpack(source, sha, tmp_path / "out", ENV)
    out = tmp_path / "out"
    found = {
        p.relative_to(out).as_posix(): p.read_bytes()
        for p in out.rglob("*")
        if p.is_file()
    }
    assert found == FILES
    assert sorted(p.name for p in source.iterdir()) == [
        frontend.MANIFEST,
        frontend.ARCHIVE,
    ]


@pytest.mark.parametrize("name", sorted(ENV))
def test_artifact_of_another_origin_is_refused(tmp_path: Path, name: str) -> None:
    source, sha = build(tmp_path)
    with pytest.raises(Refused, match="outra execução"):
        frontend.unpack(source, sha, tmp_path / "out", {**ENV, name: "x"})
    assert not (tmp_path / "out").exists()


def test_manifest_other_than_the_quality_output_is_refused(tmp_path: Path) -> None:
    source, sha = build(tmp_path)
    manifest = source / frontend.MANIFEST
    manifest.write_bytes(manifest.read_bytes() + b" ")
    with pytest.raises(Refused, match="diverge do Quality"):
        frontend.read(source, sha, ENV)


def forge(source: Path, entries: list[tuple[str, bytes, int]]) -> str:
    """Manifest coerente com um ZIP malicioso: as regras de caminho e tipo precisam bastar."""
    with zipfile.ZipFile(source / frontend.ARCHIVE, "w") as bundle:
        for name, data, mode in entries:
            entry = zipfile.ZipInfo(name)
            entry.external_attr = mode << 16
            bundle.writestr(entry, data)
    record = json.loads((source / frontend.MANIFEST).read_text())
    record["files"] = {name: frontend.digest(data) for name, data, _ in entries}
    data = json.dumps(record).encode()
    (source / frontend.MANIFEST).write_bytes(data)
    return frontend.digest(data)


REGULAR = stat.S_IFREG | 0o644


@pytest.mark.filterwarnings("ignore:Duplicate name")
@pytest.mark.parametrize(
    "entry",
    [
        ("../x.js", b"", REGULAR),
        ("/etc/x.js", b"", REGULAR),
        ("assets/../../x.js", b"", REGULAR),
        ("assets\\x.js", b"", REGULAR),
        ("assets/x.sh", b"", REGULAR),
        ("config.json", b"{}", REGULAR),
        ("assets/", b"", stat.S_IFDIR | 0o755),
        ("assets/x.js", b"/etc/passwd", stat.S_IFLNK | 0o777),
        ("index.html", b"outro", REGULAR),
        ("assets/big.js", b"0" * (frontend.MAX_BYTES + 1), REGULAR),
    ],
)
def test_unexpected_entries_are_refused(
    tmp_path: Path, entry: tuple[str, bytes, int]
) -> None:
    source, _ = build(tmp_path)
    sha = forge(source, [("index.html", INDEX, REGULAR), entry])
    with pytest.raises(Refused):
        frontend.unpack(source, sha, tmp_path / "out", ENV)
    assert not (tmp_path / "out").exists()


def test_changed_content_is_refused(tmp_path: Path) -> None:
    source, sha = build(tmp_path)
    (source / frontend.ARCHIVE).unlink()
    frontend.archive({**FILES, "favicon.svg": b"outro"}, source / frontend.ARCHIVE)
    with pytest.raises(Refused, match="conteúdo"):
        frontend.read(source, sha, ENV)


def test_build_with_symlink_or_unexpected_file_is_refused(tmp_path: Path) -> None:
    for name in (".env", "link.js"):
        dist = tmp_path / name / "dist"
        (dist / "assets").mkdir(parents=True)
        (dist / "index.html").write_bytes(INDEX)
        if name == ".env":
            (dist / name).write_text("SEGREDO=1")
        else:
            (dist / "assets" / name).symlink_to("/etc/passwd")
        with pytest.raises(Refused):
            frontend.pack(dist, tmp_path / name / "artifact", ENV)


SITE = "https://site.example.net"
API = "https://api.example.net/lab"
CONFIG = {"lab_id": "aws-001", "provider": "aws", "api_url": API, "auth": {"id": "x"}}
SECURITY = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "strict-transport-security": "max-age=1",
    "content-security-policy": "default-src 'none'; script-src 'self'; frame-ancestors 'none'",
}
SERVED = INDEX.replace(b"'self'", b"'self' https://api.example.net")


def check(**changes: Any) -> list[str]:
    """Site correto, com uma resposta trocada por vez."""

    def fetch(
        url: str, method: str = "GET", headers: dict[str, str] | None = None
    ) -> frontend.Reply:
        if method == "OPTIONS":
            assert headers and "authorization" not in {k.lower() for k in headers}
            granted = changes.get("cors", lambda origin: origin == SITE)
            if not granted(headers["Origin"]):
                return 204, {}, b""
            return (
                changes.get("preflight", 204),
                {
                    "access-control-allow-origin": changes.get(
                        "origin", headers["Origin"]
                    ),
                    "access-control-allow-headers": "authorization, content-type",
                    **changes.get("extra", {}),
                },
                b"",
            )
        if method == "POST":
            return changes.get("post", 405), {}, b""
        if url.startswith("http:"):
            return changes.get("http", (301, {"location": SITE + "/"}, b""))
        path = url.removeprefix(SITE + "/")
        if path == "config.json":
            return 200, {}, json.dumps(changes.get("config", CONFIG)).encode()
        if path:
            return 200, {}, changes.get("asset", FILES[path])
        return (
            200,
            {**SECURITY, **changes.get("headers", {})},
            changes.get("index", SERVED),
        )

    preflights = [
        ("GET", API + "/shipments", "authorization"),
        ("POST", API + "/shipment-events", "content-type,authorization"),
    ]
    return frontend.accept(SITE, FILES, CONFIG, preflights, fetch)


def test_published_site_is_accepted() -> None:
    assert len(check()) == 2


@pytest.mark.parametrize(
    "change",
    [
        {"http": (200, {}, b"")},
        {"http": (301, {"location": "https://outro.example"}, b"")},
        {"index": SERVED + b"<script>"},
        {"index": INDEX},
        {"index": INDEX.replace(b"'self'", b"'self' https://api.example.net https:")},
        {"asset": b"outro"},
        {"config": {**CONFIG, "api_url": "https://outro.example"}},
        {"config": {**CONFIG, "client_secret": "x"}},
        {"post": 200},
        {"headers": {"x-frame-options": ""}},
        {"headers": {"strict-transport-security": ""}},
        {"headers": {"content-security-policy": "default-src *"}},
        {"cors": lambda origin: True},
        {"cors": lambda origin: False},
        {"origin": "*"},
        {"preflight": 401},
        {"extra": {"access-control-allow-headers": "content-type"}},
        {"extra": {"access-control-allow-credentials": "true"}},
    ],
)
def test_divergent_site_is_refused(change: dict[str, Any]) -> None:
    with pytest.raises(Refused):
        check(**change)

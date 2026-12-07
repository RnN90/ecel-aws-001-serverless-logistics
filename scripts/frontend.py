"""Frontend entre os jobs: artifact do Quality, conferência antes do uso e aceite do site publicado.

O Quality empacota o build em web.zip e descreve cada arquivo, o commit e a execução em web-manifest.json. O SHA-256
do manifest segue como output do job, e os jobs seguintes só extraem o artifact que corresponde a ele. Nada do
artifact é executado. Arquivo idêntico no AWS-001 e no AZURE-001.
"""

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import time
from collections.abc import Callable
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile, ZipInfo

from pipeline import Refused, context

ARCHIVE, MANIFEST = "web.zip", "web-manifest.json"
# Formato exato do build do Vite. Caminho absoluto, "..", barra invertida ou outra extensão não casam.
FILE = re.compile(r"index\.html|favicon\.svg|assets/[A-Za-z0-9_-]+\.(?:js|css)")
MAX_FILES, MAX_BYTES = 50, 10_000_000
SELF = "connect-src 'self'"
HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def archive(files: dict[str, bytes], out: Path) -> None:
    """ZIP determinístico, só com arquivos regulares."""
    with ZipFile(out, "x") as bundle:
        for name, data in sorted(files.items()):
            entry = ZipInfo(name)
            entry.compress_type = ZIP_DEFLATED
            entry.external_attr = (stat.S_IFREG | 0o644) << 16
            bundle.writestr(entry, data)


def checked(files: dict[str, Any], size: int) -> None:
    if "index.html" not in files or not all(FILE.fullmatch(name) for name in files):
        raise Refused("frontend com caminho ou tipo de arquivo inesperado")
    if len(files) > MAX_FILES or size > MAX_BYTES:
        raise Refused("frontend acima do limite de arquivos ou de tamanho")


def pack(dist: Path, out: Path, environ: dict[str, str]) -> str:
    """Empacota o build e devolve o SHA-256 do manifest."""
    files = {}
    for path in dist.rglob("*"):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise Refused("build do frontend com link ou arquivo especial")
        if path.is_file():
            files[path.relative_to(dist).as_posix()] = path.read_bytes()
    checked(files, sum(map(len, files.values())))
    if files["index.html"].count(SELF.encode()) != 1:
        raise Refused("index.html sem a CSP esperada")
    out.mkdir(mode=0o700)
    archive(files, out / ARCHIVE)
    record = {
        **context(environ),
        "files": {name: digest(data) for name, data in sorted(files.items())},
    }
    data = (json.dumps(record, indent=1) + "\n").encode()
    (out / MANIFEST).write_bytes(data)
    return digest(data)


def read(source: Path, sha256: str, environ: dict[str, str]) -> dict[str, bytes]:
    """Arquivos do artifact, só se forem os do Quality desta execução, deste commit e deste workflow."""
    for name in (ARCHIVE, MANIFEST):
        if (source / name).is_symlink() or not (source / name).is_file():
            raise Refused("artifact do frontend incompleto")
    data = (source / MANIFEST).read_bytes()
    if digest(data) != sha256:
        raise Refused("manifest do frontend diverge do Quality")
    record = json.loads(data)
    for name, value in context(environ).items():
        if record.get(name) != value:
            raise Refused("frontend de outra execução, commit ou workflow: " + name)
    try:
        with ZipFile(source / ARCHIVE) as bundle:
            entries = bundle.infolist()
            names = [entry.filename for entry in entries]
            # Tamanho conferido antes da leitura; nomes repetidos não fecham com o manifest.
            checked(dict.fromkeys(names), sum(entry.file_size for entry in entries))
            if sorted(names) != sorted(record["files"]):
                raise Refused("arquivos do frontend divergem do manifest")
            if not all(stat.S_ISREG(entry.external_attr >> 16) for entry in entries):
                raise Refused("artifact do frontend com link ou arquivo especial")
            files = {entry.filename: bundle.read(entry) for entry in entries}
    except BadZipFile:
        raise Refused("artifact do frontend corrompido") from None
    if {name: digest(data) for name, data in files.items()} != record["files"]:
        raise Refused("conteúdo do frontend diverge do manifest")
    return files


def unpack(source: Path, sha256: str, out: Path, environ: dict[str, str]) -> None:
    files = read(source, sha256, environ)
    out.mkdir(mode=0o700)
    for name, data in files.items():
        (out / name).parent.mkdir(exist_ok=True)
        (out / name).write_bytes(data)


Reply = tuple[int, dict[str, str], bytes]


def request(
    url: str, method: str = "GET", headers: dict[str, str] | None = None
) -> Reply:
    """Uma requisição, sem seguir redirects e sem credenciais."""
    parts = urlsplit(url)
    kind = HTTPSConnection if parts.scheme == "https" else HTTPConnection
    connection = kind(parts.netloc, timeout=20)
    try:
        connection.request(method, parts.path or "/", headers=headers or {})
        response = connection.getresponse()
        values = {name.lower(): value for name, value in response.getheaders()}
        return response.status, values, response.read(MAX_BYTES)
    finally:
        connection.close()


def accept(
    site: str,
    files: dict[str, bytes],
    expected: dict[str, Any],
    preflights: list[tuple[str, str, str]],
    fetch: Callable[..., Reply] = request,
) -> list[str]:
    """Site publicado: HTTPS, arquivos do artifact, configuração do ciclo, headers e CORS só para esta origem."""

    def need(condition: bool, message: str) -> None:
        if not condition:
            raise Refused("aceite do frontend: " + message)

    need(bool(re.fullmatch(r"https://[a-z0-9.-]+", site)), "URL do site inválida")
    status, headers, _ = fetch(site.replace("https", "http", 1) + "/")
    location = headers.get("location", "")
    need(status in (301, 302, 307, 308), "HTTP sem redirect")
    need(location.startswith(site), "redirect de HTTP para outro destino")

    status, headers, index = fetch(site + "/")
    need(status == 200, f"index.html HTTP {status}")
    for name, value in HEADERS.items():
        need(headers.get(name, "").lower() == value.lower(), "header " + name)
    need("max-age=" in headers.get("strict-transport-security", ""), "header HSTS")
    policy = headers.get("content-security-policy", "")
    for directive in (
        "default-src 'none'",
        "script-src 'self'",
        "frame-ancestors 'none'",
    ):
        need(directive in policy, "CSP sem " + directive)
    need("unsafe" not in policy, "CSP com unsafe")
    # O Deploy só troca o connect-src do HTML: desfeita a troca, o arquivo é o do artifact.
    found = re.findall(rb"connect-src [^;\"]*", index)
    need(len(found) == 1, "index.html sem a CSP esperada")
    need(index.replace(found[0], SELF.encode()) == files["index.html"], "index.html")
    allowed = found[0].decode().split()[1:]
    api = "https://" + str(urlsplit(expected["api_url"]).hostname)
    need(api in allowed and "https:" not in allowed, "connect-src do HTML")
    need(not any("*" in source for source in allowed), "connect-src com curinga")

    for name, data in files.items():
        if name != "index.html":
            status, _, body = fetch(f"{site}/{name}")
            need(status == 200 and body == data, "arquivo " + name)
    status, _, body = fetch(site + "/config.json")
    need(status == 200 and json.loads(body) == expected, "config.json")
    status, _, _ = fetch(site + "/", "POST")
    need(status in (403, 405), f"POST no site HTTP {status}")

    for method, url, requested in preflights:
        for origin in (site, "https://example.com"):
            status, headers, _ = fetch(
                url,
                "OPTIONS",
                {
                    "Origin": origin,
                    "Access-Control-Request-Method": method,
                    "Access-Control-Request-Headers": requested,
                },
            )
            granted = headers.get("access-control-allow-origin")
            if origin == site:
                need(status in (200, 204), f"preflight {method} HTTP {status}")
                need(granted == site, f"CORS {method} recusa o site")
                names = headers.get("access-control-allow-headers", "").lower()
                need(
                    set(requested.split(",")) <= set(re.split(r",\s*", names)),
                    f"headers do CORS {method}",
                )
                need(
                    headers.get("access-control-allow-credentials") != "true",
                    "CORS com credenciais",
                )
            else:
                need(granted is None, f"CORS {method} aceita outra origem")
    return [
        f"Frontend: HTTPS, {len(files)} arquivos iguais ao artifact, config.json deste ciclo e headers de segurança.",
        f"CORS: {len(preflights)} preflights sem autenticação, só para a origem do frontend.",
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    make = sub.add_parser("pack")
    make.add_argument("--dist", type=Path, required=True)
    make.add_argument("--out", type=Path, required=True)
    extract = sub.add_parser("unpack")
    extract.add_argument("--out", type=Path, required=True)
    check = sub.add_parser("accept")
    check.add_argument("--site", required=True)
    check.add_argument(
        "--config", type=Path, required=True, help="config.json esperado"
    )
    check.add_argument("--submit-path", required=True)
    check.add_argument("--headers", required=True, help="headers do CORS, com vírgula")
    for item in (extract, check):
        item.add_argument("--source", type=Path, required=True)
        item.add_argument("--sha256", required=True)
    args = parser.parse_args(argv)
    environ = dict(os.environ)
    try:
        if args.command == "pack":
            print(pack(args.dist, args.out, environ))
        elif args.command == "unpack":
            unpack(args.source, args.sha256, args.out, environ)
            print("PASS: frontend " + args.sha256)
        else:
            files = read(args.source, args.sha256, environ)
            expected = json.loads(args.config.read_text())
            base = expected["api_url"]
            preflights = [
                ("GET", base + "/shipments", args.headers),
                ("POST", base + args.submit_path, "content-type," + args.headers),
            ]
            # A borda pode levar alguns minutos para servir a publicação.
            for delay in (15, 30, 60, 60, 60, None):
                try:
                    result = accept(args.site, files, expected, preflights)
                    break
                except (Refused, OSError, HTTPException, ValueError) as error:
                    if delay is None:
                        if isinstance(error, Refused):
                            raise
                        raise Refused(
                            "aceite do frontend: " + type(error).__name__
                        ) from None
                    time.sleep(delay)
            print("\n".join(result))
    except Refused as error:
        print("REFUSED: " + str(error), file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

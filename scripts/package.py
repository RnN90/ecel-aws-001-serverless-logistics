"""Empacota somente os módulos Lambda em um ZIP reprodutível."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    target = ROOT / "local/handlers.zip"
    target.parent.mkdir(exist_ok=True)
    with ZipFile(target, "w") as archive:
        for name in (
            "contract.py",
            "handlers.py",
            "query.py",
            "shipment_collections.py",
        ):
            entry = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.external_attr = 0o100644 << 16
            archive.writestr(
                entry, (ROOT / "src" / name).read_bytes(), compress_type=ZIP_DEFLATED
            )


if __name__ == "__main__":
    main()

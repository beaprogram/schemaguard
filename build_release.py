"""Package SchemaGuard as a portable executable Python archive."""
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).parent
build = ROOT / "build"
build.mkdir(exist_ok=True)
package = build / "schemaguard.pyz"

with ZipFile(package, "w") as archive:
    for name, data in (
        ("__main__.py", b"from schemaguard import main\nraise SystemExit(main())\n"),
        ("schemaguard.py", (ROOT / "schemaguard.py").read_bytes()),
    ):
        entry = ZipInfo(name)
        entry.compress_type = ZIP_DEFLATED
        archive.writestr(entry, data)
checksum = sha256(package.read_bytes()).hexdigest()
(build / "SHA256SUMS").write_text(f"{checksum}  {package.name}\n")
print(package)

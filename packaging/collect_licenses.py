"""Put the license of everything in the packaged app into its ``licenses`` folder."""

import re
import shutil
import sys
import sysconfig
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORDS = ("LICEN", "COPYING", "NOTICE", "AUTHORS")


def runtime_packages(name: str, found: dict[str, metadata.Distribution]) -> None:
    """Add the packages that ``name`` needs at run time, and what those need."""
    for line in metadata.requires(name) or []:
        requirement, _, marker = line.partition(";")
        if "extra" in marker:
            continue
        package = re.match(r"[\w.-]+", requirement).group().lower().replace("_", "-")
        if package in found:
            continue
        try:
            found[package] = metadata.distribution(package)
        except metadata.PackageNotFoundError:
            continue  # For another system.
        runtime_packages(package, found)


def main(target: Path) -> None:
    """Fill ``target``. Stops the build when a package has no license file."""
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True)
    packages: dict[str, metadata.Distribution] = {}
    runtime_packages("winaloftlive", packages)
    packages["pyinstaller"] = metadata.distribution("pyinstaller")
    lines = ["Packages in this build. Each folder here has the license of one package.", ""]
    for name, package in sorted(packages.items()):
        info = package.metadata
        license_name = info.get("License-Expression") or (info.get("License") or "").split("\n")[0]
        lines.append(f"{info['Name']} {package.version}: {license_name or 'see its folder'}")
        lines.append(f"    https://pypi.org/project/{info['Name']}/{package.version}/")
        files = [f for f in package.files or [] if any(w in f.name.upper() for w in WORDS)]
        files = [f for f in files if f.suffix.lower() not in (".py", ".pyc")]
        if not files:
            sys.exit(f"{name} has no license file")
        for file in files:
            place = "-".join(p for p in file.parts if not p.endswith(".dist-info"))
            goal = target / name / place.removeprefix("licenses-")
            goal.parent.mkdir(exist_ok=True)
            shutil.copyfile(package.locate_file(file), goal)
    (target / "PACKAGES.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    python = Path(sysconfig.get_path("stdlib")) / "LICENSE.txt"
    if not python.exists():
        python = Path(sys.base_prefix) / "LICENSE.txt"
    shutil.copyfile(python, target / "Python-LICENSE.txt")
    for file in (ROOT / "LICENSES").iterdir():
        shutil.copyfile(file, target / file.name)


if __name__ == "__main__":
    main(Path(sys.argv[1]))

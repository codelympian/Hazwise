"""Download the three public reports for the real-document eval into data/real/.

    python scripts/download_real.py

The PDFs are public US government reports. They are not committed (data/real/ is
git-ignored, ADR-084); this script fetches them from the publishers and checks each
file's SHA-256, so every run of `make eval-real` scores the same bytes. A file that is
already present with the right hash is not downloaded again.
"""

import hashlib
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "data" / "real"
TIMEOUT_S = 60


@dataclass(frozen=True)
class Report:
    file: str  # the name the eval cases use
    url: str
    sha256: str
    description: str


REPORTS = (
    Report(
        "bsee-mp64-panel-report.pdf",
        "https://bsee.gov/sites/bsee.gov/files/2024-08/MP%2064%20No-19%20Report%2030May24.pdf",
        "d76f6d9fa06dd330d5ba070e1c037fdf37bb719340a97dd3dd1d530e3e949ca3",
        "BSEE Panel Report 2024-01, Main Pass 64 #19 hydraulic workover unit fatality",
    ),
    Report(
        "csb-incident-reports-vol4.pdf",
        "https://www.csb.gov/assets/1/6/Incident_Reports_Volume_4_2026-02-18.pdf",
        "8f73eb457ff3dc7b16198616453637b6b57b583de59440ddb42736d03664acce",
        "CSB Incident Reports, Volume 4 (13 incidents)",
    ),
    Report(
        "csb-bio-lab-conyers.pdf",
        "https://csb.gov/assets/1/6/Bio-Lab_Report__PUBLIC_RECORD_COPY_.pdf",
        "bdc6fec3c673b1ef4cbd925a0c278b28cf0931e01d41653a3c01185ae7a82842",
        "CSB investigation report, Bio-Lab Conyers fire",
    ),
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fetch(report: Report) -> str:
    """Download one report unless a good copy is already there. Returns what happened."""
    path = TARGET / report.file
    if path.exists() and _sha256(path) == report.sha256:
        return "present"
    request = urllib.request.Request(report.url, headers={"User-Agent": "hazwise-eval/1.0"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:  # noqa: S310 - fixed https URLs
        data = response.read()
    digest = hashlib.sha256(data).hexdigest()
    if digest != report.sha256:
        raise ValueError(
            f"{report.file}: SHA-256 {digest} does not match the expected {report.sha256}. "
            "The publisher may have replaced the file; check it before updating the hash."
        )
    partial = path.with_suffix(".part")
    partial.write_bytes(data)
    partial.replace(path)  # never leave a half-written PDF under the real name
    return "downloaded"


def main() -> int:
    TARGET.mkdir(parents=True, exist_ok=True)
    failures = 0
    for report in REPORTS:
        try:
            print(f"{fetch(report):<10} {report.file}  ({report.description})")
        except (OSError, ValueError) as exc:
            failures += 1
            print(f"FAILED     {report.file}: {exc}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

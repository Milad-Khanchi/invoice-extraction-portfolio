"""Estimate one release's registry storage from digest-pinned manifests."""

import json
import re
import subprocess
import sys

MIB = 1024**2


def inspect(reference):
    return subprocess.check_output(
        ["docker", "buildx", "imagetools", "inspect", "--raw", reference]
    )


def footprint(reference, fetch=inspect):
    repository, digest = reference.split("@")
    blobs = {}

    def record(key, size):
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", key):
            raise ValueError("Expected a SHA-256 digest")
        if type(size) is not int or size <= 0 or blobs.setdefault(key, size) != size:
            raise ValueError("Invalid or inconsistent descriptor size")

    def visit(key, size=None):
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", key):
            raise ValueError("Expected a digest-pinned manifest")
        raw = fetch(f"{repository}@{key}")
        record(key, len(raw) if size is None else size)
        manifest = json.loads(raw)
        if manifest.get("manifests"):
            for child in manifest["manifests"]:
                visit(child["digest"], child["size"])
        else:
            for item in [manifest["config"], *manifest["layers"]]:
                record(item["digest"], item["size"])

    visit(digest)
    return blobs


def report(references):
    if len(references) != 2:
        raise ValueError("Expected backend and frontend references")
    combined = {}
    lines = []
    for reference in references:
        blobs = footprint(reference)
        lines.append(f"Registry estimate: {sum(blobs.values()) / MIB:.2f} MiB `{reference}`")
        combined.update(blobs)
    total = sum(combined.values())
    lines.append(f"Registry estimate: {total / MIB:.2f} MiB combined after deduplication")
    lines.append("Registry estimate: 512 MiB-month shared across the billing account. "
                 "Excludes existing usage, other releases and transfer.")
    return "\n\n".join(lines)


if __name__ == "__main__":
    print(report(sys.argv[1:]))

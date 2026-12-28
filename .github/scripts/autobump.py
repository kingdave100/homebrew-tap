#!/usr/bin/env python3
"""Update the tap's upstream packages without Homebrew or a macOS runner."""

import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = "Support/discord+equicord/pinned_update.json"
MANIFEST_URL = ("https://updates.discord.com/distributions/app/manifests/latest"
                "?channel=stable&platform=osx&arch=arm64")
DISCORD_BLOCK = re.compile(
    r'(  on_monterey :or_newer do\n    version ")([^"\n]+)'
    r'("\n    sha256 ")([0-9a-f]{64})(")'
)
NUVIO_BLOCK = re.compile(
    r'(  version ")([^"\n]+)("\n  sha256 arm:   ")([0-9a-f]{64})'
    r'(",\n         intel: ")([0-9a-f]{64})(")'
)


def curl(*args):
    # Bound requests and ride out transient upstream errors (e.g. GitHub's
    # release CDN briefly returning 504s right after a release is published).
    return subprocess.check_output(
        ["curl", "--fail", "--location", "--silent", "--show-error",
         "--retry", "6", "--retry-all-errors", "--retry-delay", "10",
         "--retry-max-time", "180",
         "--connect-timeout", "10", "--max-time", "120", *args],
        text=True,
    ).strip()


def version_key(version):
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError(f"Invalid upstream version: {version!r}")
    return tuple(map(int, version.split(".")))


def nuvio_key(version):
    # Upstream tags look like 0.1.45-beta; a stable release sorts last.
    match = re.fullmatch(r"(\d+\.\d+\.\d+)(?:-(alpha|beta|rc))?", version)
    if not match:
        raise ValueError(f"Invalid Nuvio version: {version!r}")
    return version_key(match[1]), ("alpha", "beta", "rc", None).index(match[2])


def should_update(current, latest, force, key=version_key):
    old, new = key(current), key(latest)
    if new < old:
        raise ValueError(f"Refusing downgrade from {current} to {latest}")
    return new > old or force


def bump_discord(version, cask):
    version_key(version)
    original = cask.read_text()
    if len(DISCORD_BLOCK.findall(original)) != 1:
        raise ValueError("Expected one modern Discord version/checksum block")
    # The cask pins Discord's updater to this manifest, so it must describe
    # the version being packaged. Discord only serves the latest one, and it
    # is the same for both architectures.
    manifest = curl(MANIFEST_URL)
    host = json.loads(manifest)["full"]["host_version"]
    if ".".join(map(str, host)) != version:
        raise ValueError(f"Update manifest is for {host}, not {version}")
    with tempfile.TemporaryDirectory() as directory:
        asset = Path(directory) / "Discord.dmg"
        curl("--output", str(asset),
             f"https://stable.dl2.discordapp.net/distro/app/stable/osx"
             f"/universal/{version}/Discord.dmg")
        # Stream the large DMG rather than keeping it in memory.
        digest = hashlib.sha256()
        with asset.open("rb") as download:
            for chunk in iter(lambda: download.read(1024 * 1024), b""):
                digest.update(chunk)
    updated = DISCORD_BLOCK.sub(
        lambda m: m[1] + version + m[3] + digest.hexdigest() + m[5], original
    )
    # Preserve the legacy Big Sur release and every other part of the cask.
    cask.write_text(updated)
    pinned = cask.parents[1] / MANIFEST
    pinned.parent.mkdir(parents=True, exist_ok=True)
    pinned.write_text(manifest + "\n")


def nuvio_digests(release):
    """Return the arm64 and x86_64 DMG checksums GitHub computed on upload."""
    version = release["tag_name"]
    digests = {a["name"]: a.get("digest") or "" for a in release["assets"]}
    result = []
    for arch in ("arm64", "x86_64"):
        name = f"Nuvio-macOS-{arch}-{version}.dmg"
        match = re.fullmatch(r"sha256:([0-9a-f]{64})", digests.get(name, ""))
        if not match:
            raise ValueError(f"No checksum for Nuvio asset {name}")
        result.append(match[1])
    return result


def bump_nuvio(version, digests, cask):
    nuvio_key(version)
    arm, intel = digests
    original = cask.read_text()
    if len(NUVIO_BLOCK.findall(original)) != 1:
        raise ValueError("Expected one Nuvio version/checksum block")
    cask.write_text(NUVIO_BLOCK.sub(
        lambda m: m[1] + version + m[3] + arm + m[5] + intel + m[7], original
    ))


def main():
    formula = ROOT / "Formula/equilotl-cli.rb"
    cask = ROOT / "Casks/discord+equicord.rb"
    nuvio = ROOT / "Casks/nuvio.rb"
    equilotl_versions = re.findall(
        r'Equilotl/releases/download/v([^/]+)/EquilotlCli-universal',
        formula.read_text(),
    )
    if len(equilotl_versions) != 1:
        raise ValueError("Expected one Equilotl URL in the formula")
    blocks = list(DISCORD_BLOCK.finditer(cask.read_text()))
    if len(blocks) != 1:
        raise ValueError("Expected one modern Discord version/checksum block")
    nuvio_blocks = list(NUVIO_BLOCK.finditer(nuvio.read_text()))
    if len(nuvio_blocks) != 1:
        raise ValueError("Expected one Nuvio version/checksum block")

    headers = ["-H", "Accept: application/vnd.github+json"]
    if token := os.environ.get("GH_TOKEN"):
        headers += ["-H", f"Authorization: Bearer {token}"]
    release = json.loads(curl(
        *headers, "https://api.github.com/repos/Equicord/Equilotl/releases/latest"
    ))
    latest_equilotl = release["tag_name"].removeprefix("v")
    nuvio_release = json.loads(curl(
        *headers,
        "https://api.github.com/repos/NuvioMedia/NuvioDesktop/releases/latest",
    ))
    latest_nuvio = nuvio_release["tag_name"]
    discord_url = curl(
        "--head", "--output", os.devnull, "--write-out", "%{url_effective}",
        "https://discord.com/api/download/stable?platform=osx",
    )
    # The redirect only reports the version; the DMG is always hashed from the
    # cask's own distro URL. Discord stopped publishing the older apps/osx
    # path as of 0.0.422, and it served a different file anyway.
    match = re.fullmatch(
        r'https://(?:dl\.discordapp\.net|stable\.dl2?\.discordapp\.net)'
        r'/(?:apps/osx|distro/app/stable/osx/universal)'
        r'/(\d+\.\d+\.\d+)/Discord\.dmg', discord_url
    )
    if not match:
        raise ValueError(f"Unrecognized Discord download URL: {discord_url!r}")
    latest_discord = match[1]
    force = os.environ.get("FORCE", "false").lower() == "true"
    # Validate every lookup before downloading or modifying any package.
    update_equilotl = should_update(equilotl_versions[0], latest_equilotl, force)
    update_discord = should_update(blocks[0][2], latest_discord, force)
    update_nuvio = should_update(nuvio_blocks[0][2], latest_nuvio, force, nuvio_key)
    if update_nuvio:
        digests = nuvio_digests(nuvio_release)
    if update_equilotl:
        print(f"Updating Equilotl to {latest_equilotl}", flush=True)
        runpy.run_path(str(ROOT / ".github/scripts/bump-equilotl.py"))["bump"](
            latest_equilotl, formula
        )
    if update_discord:
        print(f"Updating Discord to {latest_discord}", flush=True)
        bump_discord(latest_discord, cask)
    if update_nuvio:
        print(f"Updating Nuvio to {latest_nuvio}", flush=True)
        bump_nuvio(latest_nuvio, digests, nuvio)
    if not (update_equilotl or update_discord or update_nuvio):
        print("All packages are current; skipping asset downloads.")


if __name__ == "__main__":
    main()

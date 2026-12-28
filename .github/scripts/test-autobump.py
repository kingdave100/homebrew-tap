#!/usr/bin/env python3
"""Offline regression tests for package updates and failed upstream requests."""
import hashlib
import importlib.util
import json
import re
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parents[1]
spec = importlib.util.spec_from_file_location("autobump", SCRIPTS / "autobump.py")
updater = importlib.util.module_from_spec(spec)
spec.loader.exec_module(updater)


class AutobumpTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for file in ("Formula/equilotl-cli.rb", "Casks/discord+equicord.rb",
                     "Casks/nuvio.rb", ".github/scripts/bump-equilotl.py", updater.MANIFEST):
            target = self.root / file
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / file, target)
        self.formula = self.root / "Formula/equilotl-cli.rb"
        self.cask = self.root / "Casks/discord+equicord.rb"
        self.original_formula = self.formula.read_text()
        self.original_cask = self.cask.read_text()
        self.manifest = self.root / updater.MANIFEST
        self.original_manifest = self.manifest.read_text()
        self.manifest_version = None
        # Start from whatever the tap currently ships so autobumps don't break these.
        self.equilotl = re.search(
            r"releases/download/v([^/]+)/", self.original_formula
        )[1]
        block = updater.DISCORD_BLOCK.search(self.original_cask)
        self.discord, self.discord_sha = block[2], block[4]
        self.discord_url = "https://stable.dl2.discordapp.net/distro/app/stable/osx/universal/{}/Discord.dmg"
        self.nuvio_cask = self.root / "Casks/nuvio.rb"
        self.original_nuvio = self.nuvio_cask.read_text()
        block = updater.NUVIO_BLOCK.search(self.original_nuvio)
        self.nuvio, self.nuvio_shas = block[2], (block[4], block[6])
        self.nuvio_assets = None
        self.downloads = []
        self.force = False

    def nuvio_release(self):
        assets = self.nuvio_assets
        if assets is None:
            assets = [
                {"name": f"Nuvio-macOS-{arch}-{self.nuvio}.dmg",
                 "digest": "sha256:" + digit * 64}
                for arch, digit in (("arm64", "a"), ("x86_64", "b"))
            ]
        return {"tag_name": self.nuvio, "assets": assets}

    def curl(self, *args):
        if args[-1].endswith("/NuvioDesktop/releases/latest"):
            return json.dumps(self.nuvio_release())
        if args[-1].endswith("/releases/latest"):
            return json.dumps({"tag_name": "v" + self.equilotl})
        if "--head" in args:
            return self.discord_url.format(self.discord)
        if args[-1] == updater.MANIFEST_URL:
            version = self.manifest_version or self.discord
            return json.dumps(
                {"full": {"host_version": list(updater.version_key(version))}}
            )
        self.downloads.append(args[-1])
        Path(args[args.index("--output") + 1]).write_bytes(b"discord fixture")
        return ""

    def execute(self):
        with patch.object(updater, "ROOT", self.root), \
             patch.object(updater, "curl", side_effect=self.curl), \
             patch.dict("os.environ", {"FORCE": str(self.force).lower()}):
            updater.main()

    def test_current_versions_skip_downloads(self):
        self.execute()
        self.assertEqual(self.downloads, [])
        self.assertEqual(self.formula.read_text(), self.original_formula)
        self.assertEqual(self.cask.read_text(), self.original_cask)
        self.assertEqual(self.nuvio_cask.read_text(), self.original_nuvio)

    def next_nuvio(self):
        return self.bump_version(self.nuvio.partition("-")[0]) + "-beta"

    def test_nuvio_update_changes_version_and_both_checksums(self):
        old, self.nuvio = self.nuvio, self.next_nuvio()
        self.execute()
        expected = (self.original_nuvio.replace(f'"{old}"', f'"{self.nuvio}"')
                    .replace(self.nuvio_shas[0], "a" * 64)
                    .replace(self.nuvio_shas[1], "b" * 64))
        self.assertEqual(self.nuvio_cask.read_text(), expected)
        self.assertEqual(self.cask.read_text(), self.original_cask)
        self.assertEqual(self.formula.read_text(), self.original_formula)
        self.assertEqual(self.downloads, [])

    def test_nuvio_missing_asset_or_digest_changes_nothing(self):
        self.nuvio = self.next_nuvio()
        self.discord = self.bump_version(self.discord)
        arm = {"name": f"Nuvio-macOS-arm64-{self.nuvio}.dmg",
               "digest": "sha256:" + "a" * 64}
        intel = {"name": f"Nuvio-macOS-x86_64-{self.nuvio}.dmg", "digest": None}
        for assets in ([], [arm], [arm, intel]):
            with self.subTest(assets=assets):
                self.nuvio_assets = assets
                with self.assertRaises(ValueError):
                    self.execute()
                self.assertEqual(self.nuvio_cask.read_text(), self.original_nuvio)
                self.assertEqual(self.cask.read_text(), self.original_cask)

    def test_nuvio_versions_are_ordered_and_validated(self):
        ordered = ["0.1.9-beta", "0.1.10-alpha", "0.1.10-beta", "0.1.10-rc",
                   "0.1.10", "0.1.11-alpha"]
        self.assertEqual(sorted(ordered, key=updater.nuvio_key), ordered)
        for version in ("garbage", "v0.1.10", '0.1.10"', "0.0.1-beta"):
            with self.subTest(version=version):
                self.nuvio = version
                with self.assertRaises(ValueError):
                    self.execute()
                self.assertEqual(self.nuvio_cask.read_text(), self.original_nuvio)

    def bump_version(self, version):
        major, minor, patch = updater.version_key(version)
        return f"{major}.{minor}.{patch + 1}"

    def test_discord_update_preserves_legacy_and_rest_of_cask(self):
        for url in (self.discord_url,
                    "https://dl.discordapp.net/apps/osx/{}/Discord.dmg"):
            with self.subTest(url=url):
                self.cask.write_text(self.original_cask)
                self.downloads.clear()
                self.discord_url = url
                current = updater.DISCORD_BLOCK.search(self.original_cask)[2]
                self.discord = self.bump_version(current)
                self.execute()
                digest = hashlib.sha256(b"discord fixture").hexdigest()
                expected = self.original_cask.replace(
                    f'version "{current}"', f'version "{self.discord}"'
                ).replace(self.discord_sha, digest)
                self.assertEqual(self.cask.read_text(), expected)
                self.assertEqual(self.formula.read_text(), self.original_formula)
                self.assertEqual(self.downloads, [
                    "https://stable.dl2.discordapp.net/distro/app/stable/osx"
                    f"/universal/{self.discord}/Discord.dmg"
                ])
                host = json.loads(self.manifest.read_text())["full"]["host_version"]
                self.assertEqual(host, list(updater.version_key(self.discord)))

    def test_manifest_for_another_version_preserves_cask_and_manifest(self):
        self.manifest_version = self.discord
        self.discord = self.bump_version(self.discord)
        with self.assertRaises(ValueError):
            self.execute()
        self.assertEqual(self.downloads, [])
        self.assertEqual(self.cask.read_text(), self.original_cask)
        self.assertEqual(self.manifest.read_text(), self.original_manifest)

    def test_force_refreshes_every_package(self):
        self.force = True
        assets = []
        def download(args, **kwargs):
            assets.append(args[-1])
            Path(args[args.index("--output") + 1]).write_bytes(args[-1].encode())
        with patch.object(subprocess, "run", side_effect=download):
            self.execute()
        self.assertEqual(len(assets), 1)
        self.assertTrue(assets[0].endswith("EquilotlCli-universal"))
        self.assertEqual(len(self.downloads), 1)
        self.assertNotEqual(self.formula.read_text(), self.original_formula)
        self.assertNotEqual(self.nuvio_cask.read_text(), self.original_nuvio)

    def test_failed_lookup_leaves_both_files_untouched(self):
        with patch.object(updater, "ROOT", self.root), \
             patch.object(updater, "curl", side_effect=subprocess.CalledProcessError(22, "curl")):
            with self.assertRaises(subprocess.CalledProcessError):
                updater.main()
        self.assertEqual(self.formula.read_text(), self.original_formula)
        self.assertEqual(self.cask.read_text(), self.original_cask)

    def test_equilotl_update_changes_url_and_checksum(self):
        old, self.equilotl = self.equilotl, self.bump_version(self.equilotl)
        def download(args, **kwargs):
            Path(args[args.index("--output") + 1]).write_bytes(args[-1].encode())
        with patch.object(subprocess, "run", side_effect=download):
            self.execute()
        updated = self.formula.read_text()
        self.assertNotIn(f"/v{old}/", updated)
        url = f"https://github.com/Equicord/Equilotl/releases/download/v{self.equilotl}/EquilotlCli-universal"
        self.assertIn(url, updated)
        self.assertIn(hashlib.sha256(url.encode()).hexdigest(), updated)
        self.assertEqual(self.cask.read_text(), self.original_cask)

    def test_failed_discord_download_preserves_cask(self):
        with patch.object(updater, "curl", side_effect=subprocess.CalledProcessError(22, "curl")):
            with self.assertRaises(subprocess.CalledProcessError):
                updater.bump_discord(self.bump_version(self.discord), self.cask)
        self.assertEqual(self.cask.read_text(), self.original_cask)
        self.assertEqual(self.manifest.read_text(), self.original_manifest)

    def test_failed_equilotl_download_preserves_formula(self):
        bump = __import__("runpy").run_path(str(SCRIPTS / "bump-equilotl.py"))["bump"]
        def download(args, **kwargs):
            raise subprocess.CalledProcessError(22, "curl")
        with patch.object(subprocess, "run", side_effect=download):
            with self.assertRaises(subprocess.CalledProcessError):
                bump(self.bump_version(self.equilotl), self.formula)
        self.assertEqual(self.formula.read_text(), self.original_formula)

    def test_invalid_and_older_versions_are_rejected(self):
        major, minor, patch = updater.version_key(self.discord)
        for version in ("garbage", f"{major}.{minor}.{patch - 1}"):
            with self.subTest(version=version):
                self.discord = version
                with self.assertRaises(ValueError):
                    self.execute()
                self.assertEqual(self.downloads, [])
                self.assertEqual(self.cask.read_text(), self.original_cask)

    def test_malformed_cask_is_not_modified(self):
        self.cask.write_text(self.original_cask.replace("on_monterey", "on_ventura"))
        original = self.cask.read_text()
        with self.assertRaises(ValueError):
            updater.bump_discord(self.bump_version(self.discord), self.cask)
        self.assertEqual(self.cask.read_text(), original)
        self.assertEqual(self.downloads, [])


if __name__ == "__main__":
    unittest.main()

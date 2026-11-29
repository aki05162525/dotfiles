"""Run with python3 tests/test_wezterm_activation.py (requires Nix and Bash).

Evaluate the real activation, overriding host paths and Windows commands via env vars.
All writes stay in temporary directories; no Home Manager switch is performed.
"""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]


class WeztermActivationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.activation = subprocess.check_output(
            [
                "nix",
                "eval",
                "--raw",
                '.#homeConfigurations."akihiro@wsl".config.home.activation.weztermWslConfig.data',
            ],
            cwd=REPO,
            text=True,
        )
        cls.home = subprocess.check_output(
            [
                "nix",
                "eval",
                "--raw",
                '.#homeConfigurations."akihiro@wsl".config.home.homeDirectory',
            ],
            cwd=REPO,
            text=True,
        ).strip()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.src = self.root / "source"
        self.src.mkdir()
        self.win = self.root / "Windows Home"
        self.win.mkdir()
        self.dest = self.win / ".config/wezterm"
        self.addCleanup(self._restore_permissions)
        for name in ("wezterm.lua", "appearance.lua", "workspace.local.lua", "loader.lua"):
            (self.src / name).write_text(f"-- {name}\n")
        self.version = self.root / "version"
        self.version.write_text("Linux Microsoft WSL2")
        self.mnt_c = self.root / "mnt-c"
        self.mnt_c.mkdir()
        self.mock_bin = self.root / "mock-bin"
        self.mock_bin.mkdir()
        self.mock_cmd = self.mock_bin / "cmd.exe"
        self.mock_cmd.write_text(
            '#!/usr/bin/env bash\nprintf "%s" "$MOCK_PROFILE"\nexit "$MOCK_CMD_STATUS"\n'
        )
        self.mock_cmd.chmod(0o755)
        self.mock_wslpath = self.mock_bin / "wslpath"
        self.mock_wslpath.write_text(
            '#!/usr/bin/env bash\n'
            '# Model the dangerous real wslpath behavior for empty input.\n'
            'if [[ -z "$2" ]]; then printf "."; else printf "%s" "$MOCK_HOME"; fi\n'
            'exit "$MOCK_PATH_STATUS"\n'
        )
        self.mock_wslpath.chmod(0o755)
        self.env = dict(
            os.environ,
            MOCK_PROFILE="C:\\Users\\tester\r\n",
            MOCK_HOME=str(self.win),
            MOCK_CMD_STATUS="0",
            MOCK_PATH_STATUS="0",
            WEZTERM_SYNC_SRC=str(self.src),
            WEZTERM_PROC_VERSION=str(self.version),
            WEZTERM_MNT_C=str(self.mnt_c),
            WEZTERM_CMD_EXE=str(self.mock_cmd),
            WEZTERM_WSLPATH_BIN=str(self.mock_wslpath),
        )
        self.env.pop("DRY_RUN", None)

    def _restore_permissions(self):
        for p in (self.win, self.dest):
            if p.exists() and not p.is_symlink():
                p.chmod(0o755)

    def snapshot(self):
        items = {}
        for p in self.root.rglob("*"):
            rel = p.relative_to(self.root)
            if rel.parts[0] in ("mock-bin", "mnt-c"):
                continue
            if p.is_symlink():
                items[str(rel)] = ("symlink", os.readlink(p))
            elif p.is_dir():
                items[str(rel)] = ("dir", p.stat().st_mode & 0o777)
            elif p.is_file():
                items[str(rel)] = ("file", p.read_bytes(), p.stat().st_mtime_ns)
            else:
                items[str(rel)] = ("special", p.stat().st_mode)
        return items

    def activate(self, check=True, **env):
        helpers = """
set -euo pipefail
run() {
  if [[ "${1:-}" == "mv" && -n "${MOCK_FAIL_MV_TARGET:-}" && "${!#}" == "$MOCK_FAIL_MV_TARGET" ]]; then
    return 1
  fi
  if [[ -v DRY_RUN ]]; then printf 'would run: %s\\n' "$*"; else "$@"; fi
}
"""
        result = subprocess.run(
            ["bash", "-c", helpers + self.activation],
            cwd=self.root,
            env=self.env | env,
            text=True,
            capture_output=True,
        )
        if check:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def test_activation_embeds_expected_default_paths(self):
        for expected in (
            f"{self.home}/dotfiles/wezterm",
            "/proc/version",
            "/mnt/c",
            "/mnt/c/Windows/System32/cmd.exe",
            "/usr/bin/wslpath",
        ):
            self.assertIn(expected, self.activation)

    def test_invalid_windows_home_never_writes(self):
        for env in (
            {"MOCK_CMD_STATUS": "1"},
            {"MOCK_PROFILE": ""},
            {"MOCK_PROFILE": "\r\n"},
            {"MOCK_PATH_STATUS": "1"},
            {"MOCK_HOME": "."},
            {"MOCK_HOME": str(self.root / "missing")},
        ):
            with self.subTest(env=env):
                before = self.snapshot()
                result = self.activate(**env)
                self.assertIn("スキップ", result.stderr)
                self.assertEqual(before, self.snapshot())
                self.assertFalse(self.dest.exists())
                self.assertFalse((self.root / ".config").exists())

    def test_missing_required_source_files_skip_before_touching_dest(self):
        self.activate()
        (self.dest / "obsolete.lua").write_text("keep")
        for missing in ("wezterm.lua", "loader.lua"):
            with self.subTest(missing=missing):
                src_file = self.src / missing
                backup = src_file.read_text()
                src_file.unlink()
                before = self.snapshot()
                result = self.activate()
                self.assertIn("スキップ", result.stderr)
                self.assertEqual(before, self.snapshot())
                src_file.write_text(backup)

    def test_dry_run_leaves_new_destination_absent(self):
        before = self.snapshot()
        self.activate(DRY_RUN="1")
        self.assertEqual(before, self.snapshot())
        self.assertFalse(self.dest.exists())

    def test_bootstrap_update_and_dry_run_preview(self):
        self.activate()
        self.assertNotIn("更新する予定", self.activate(DRY_RUN="1").stdout)
        target = self.win / ".wezterm.lua"
        previous = target.read_text()
        (self.src / "loader.lua").write_text("-- changed loader\n")
        self.assertIn("更新する予定", self.activate(DRY_RUN="1").stdout)
        self.assertEqual(target.read_text(), previous)
        self.activate()
        self.assertIn("-- changed loader", target.read_text())

    def test_legacy_unc_bootstrap_is_migrated(self):
        target = self.win / ".wezterm.lua"
        target.write_text(
            'WEZTERM_DOTFILES_CONFIG_DIR = "//wsl.localhost/Ubuntu/home/akihiro/dotfiles/wezterm"\n'
            '-- WezTerm config ローダー。Windows 側の ~/.wezterm.lua として\n'
            '-- scripts/install-wezterm-config.sh が生成する。\n'
            '-- WEZTERM_DOTFILES_CONFIG_DIR(設定実体のディレクトリ)はスクリプトが\n'
            '-- このファイルの先頭に書き込むので、ここでは定義しない。\n'
            'package.path = WEZTERM_DOTFILES_CONFIG_DIR .. "/?.lua;" .. package.path\n'
            '\n'
            'return dofile(WEZTERM_DOTFILES_CONFIG_DIR .. "/wezterm.lua")\n'
        )
        self.activate()
        content = target.read_text()
        self.assertTrue(
            content.startswith(
                'WEZTERM_DOTFILES_CONFIG_DIR = os.getenv("USERPROFILE") .. "/.config/wezterm"\n'
            )
        )
        self.assertIn("-- loader.lua", content)

    def test_dry_run_preserves_existing_files(self):
        self.activate()
        (self.dest / "obsolete.lua").write_text("keep during dry-run")
        (self.src / "appearance.lua").write_text("-- changed")
        before = self.snapshot()
        self.activate(DRY_RUN="1")
        self.assertEqual(before, self.snapshot())

    def test_sync_is_idempotent_and_removes_obsolete_files(self):
        self.activate()
        self.assertEqual(
            (self.dest / "workspace.local.lua").read_bytes(),
            (self.src / "workspace.local.lua").read_bytes(),
        )
        self.assertFalse((self.dest / "loader.lua").exists())
        self.assertIn("WEZTERM_DOTFILES_CONFIG_DIR", (self.win / ".wezterm.lua").read_text())
        before = self.snapshot()
        self.activate()
        self.assertEqual(before, self.snapshot())
        (self.dest / "obsolete.lua").write_text("old")
        (self.dest / "loader.lua").write_text("old loader")
        (self.src / "workspace.local.lua.example").write_text("example")
        (self.src / "appearance.lua").write_text("-- updated")
        self.activate()
        self.assertFalse((self.dest / "obsolete.lua").exists())
        self.assertFalse((self.dest / "loader.lua").exists())
        self.assertFalse((self.dest / "workspace.local.lua.example").exists())
        self.assertEqual((self.dest / "appearance.lua").read_text(), "-- updated")

    def test_unmanaged_entry_is_preserved(self):
        cases = {
            "plain": "-- hand-written config\n",
            "comment_mention": "-- my config, not WEZTERM_DOTFILES_CONFIG_DIR managed\n",
            "custom_dir": 'WEZTERM_DOTFILES_CONFIG_DIR = "C:/Users/tester/custom"\nreturn {}\n',
            "unc_with_commented_dofile": (
                'WEZTERM_DOTFILES_CONFIG_DIR = "//wsl.localhost/Ubuntu/home/akihiro/dotfiles/wezterm"\n'
                '-- return dofile(WEZTERM_DOTFILES_CONFIG_DIR .. "/wezterm.lua")\n'
                'return {}\n'
            ),
        }
        for name, text in cases.items():
            with self.subTest(case=name):
                target = self.win / ".wezterm.lua"
                if target.exists() or target.is_symlink():
                    target.unlink()
                target.write_text(text)
                result = self.activate()
                self.assertIn("dotfiles 管理外", result.stderr)
                self.assertEqual(target.read_text(), text)
                self.assertEqual(
                    (self.dest / "wezterm.lua").read_bytes(),
                    (self.src / "wezterm.lua").read_bytes(),
                )

    def test_special_target_types_are_skipped_without_overwrite(self):
        target = self.win / ".wezterm.lua"

        # Directory at target must not receive mv'd file inside it.
        target.mkdir()
        res_dir = self.activate()
        self.assertIn("通常ファイルではない", res_dir.stderr)
        self.assertTrue(target.is_dir())
        self.assertEqual(list(target.iterdir()), [])
        shutil.rmtree(target)

        # Symlink at target (both valid and dangling) must be preserved.
        real_cfg = self.win / "real.lua"
        real_cfg.write_text("-- keep symlink target\n")
        target.symlink_to(real_cfg)
        res_link = self.activate()
        self.assertIn("通常ファイルではない", res_link.stderr)
        self.assertTrue(target.is_symlink())
        self.assertEqual(real_cfg.read_text(), "-- keep symlink target\n")
        target.unlink()

        target.symlink_to(self.win / "nonexistent.lua")
        res_dangling = self.activate()
        self.assertIn("通常ファイルではない", res_dangling.stderr)
        self.assertTrue(target.is_symlink())
        target.unlink()

        # FIFO at target must not hang cmp or be overwritten.
        os.mkfifo(target)
        res_fifo = self.activate()
        self.assertIn("通常ファイルではない", res_fifo.stderr)
        self.assertTrue(target.is_fifo())
        target.unlink()

    def test_symlink_or_non_dir_dest_aborts_without_modifying_target(self):
        cfg_dir = self.dest.parent
        cfg_dir.mkdir()

        # Symlink pointing to src must abort before deleting loader.lua from src.
        self.dest.symlink_to(self.src)
        res_src_link = self.activate(check=False)
        self.assertNotEqual(res_src_link.returncode, 0)
        self.assertIn("通常のディレクトリではない", res_src_link.stderr)
        self.assertTrue(self.dest.is_symlink())
        self.assertEqual((self.src / "loader.lua").read_text(), "-- loader.lua\n")
        self.dest.unlink()

        # Symlink pointing to another directory must abort without touching target files.
        other_dir = self.root / "other-wezterm"
        other_dir.mkdir()
        (other_dir / "keep.lua").write_text("-- keep\n")
        self.dest.symlink_to(other_dir)
        res_other_link = self.activate(check=False)
        self.assertNotEqual(res_other_link.returncode, 0)
        self.assertIn("通常のディレクトリではない", res_other_link.stderr)
        self.assertEqual((other_dir / "keep.lua").read_text(), "-- keep\n")
        self.dest.unlink()

        # Regular file at destination directory path must abort without modifying it.
        self.dest.write_text("-- regular file\n")
        res_file = self.activate(check=False)
        self.assertNotEqual(res_file.returncode, 0)
        self.assertIn("通常のディレクトリではない", res_file.stderr)
        self.assertEqual(self.dest.read_text(), "-- regular file\n")
        self.dest.unlink()

        # Ancestor symlink resolving dest to the same directory as src must also abort.
        cfg_dir.rmdir()
        cfg_target = self.root / "cfg-target"
        same_src = cfg_target / "wezterm"
        same_src.mkdir(parents=True)
        for name in ("wezterm.lua", "appearance.lua", "loader.lua"):
            (same_src / name).write_text(f"-- same {name}\n")
        cfg_dir.symlink_to(cfg_target)
        res_same = self.activate(check=False, WEZTERM_SYNC_SRC=str(same_src))
        self.assertNotEqual(res_same.returncode, 0)
        self.assertIn("コピー元と同じディレクトリ", res_same.stderr)
        self.assertEqual((same_src / "loader.lua").read_text(), "-- same loader.lua\n")
        cfg_dir.unlink()

    def test_special_dest_module_aborts_nonzero(self):
        self.activate()
        dest_mod = self.dest / "appearance.lua"

        # Directory at destination module must fail visibly without moving inside it.
        dest_mod.unlink()
        dest_mod.mkdir()
        res_dir = self.activate(check=False)
        self.assertNotEqual(res_dir.returncode, 0)
        self.assertIn("通常ファイルではない", res_dir.stderr)
        self.assertTrue(dest_mod.is_dir())
        self.assertEqual(list(dest_mod.iterdir()), [])
        shutil.rmtree(dest_mod)

        # Symlink at destination module must abort without overwriting target.
        real_mod = self.win / "real-appearance.lua"
        real_mod.write_text("-- keep\n")
        dest_mod.symlink_to(real_mod)
        res_link = self.activate(check=False)
        self.assertNotEqual(res_link.returncode, 0)
        self.assertIn("通常ファイルではない", res_link.stderr)
        self.assertEqual(real_mod.read_text(), "-- keep\n")
        dest_mod.unlink()

        # FIFO at destination module must abort without hanging cmp.
        os.mkfifo(dest_mod)
        res_fifo = self.activate(check=False)
        self.assertNotEqual(res_fifo.returncode, 0)
        self.assertIn("通常ファイルではない", res_fifo.stderr)
        self.assertTrue(dest_mod.is_fifo())
        dest_mod.unlink()

    def test_write_failure_fails_visibly_and_recovers(self):
        self.activate()

        # Failure during module mv cleans up temp file, keeps old content, and recovers.
        (self.src / "appearance.lua").write_text("-- updated appearance\n")
        failed_mod = self.activate(
            check=False, MOCK_FAIL_MV_TARGET=str(self.dest / "appearance.lua")
        )
        self.assertNotEqual(failed_mod.returncode, 0)
        self.assertEqual((self.dest / "appearance.lua").read_text(), "-- appearance.lua\n")
        self.assertEqual(list(self.dest.glob(".*.tmp.*")), [])
        self.activate()
        self.assertEqual((self.dest / "appearance.lua").read_text(), "-- updated appearance\n")

        # Failure during .wezterm.lua mv cleans up temp file, keeps old content, and recovers.
        (self.src / "loader.lua").write_text("-- updated loader\n")
        failed_boot = self.activate(
            check=False, MOCK_FAIL_MV_TARGET=str(self.win / ".wezterm.lua")
        )
        self.assertNotEqual(failed_boot.returncode, 0)
        self.assertIn("-- loader.lua\n", (self.win / ".wezterm.lua").read_text())
        self.assertNotIn("-- updated loader\n", (self.win / ".wezterm.lua").read_text())
        self.assertEqual(list(self.win.glob(".*.tmp.*")), [])
        self.activate()
        self.assertIn("-- updated loader\n", (self.win / ".wezterm.lua").read_text())

    def test_non_wsl_does_nothing(self):
        self.version.write_text("Linux generic")
        before = self.snapshot()
        self.activate()
        self.assertEqual(before, self.snapshot())
        self.assertFalse(self.dest.exists())


if __name__ == "__main__":
    unittest.main()

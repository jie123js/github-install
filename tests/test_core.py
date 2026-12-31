import hashlib
import json
import socket
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import server
from backend import db, github_client, installer, paths, system_env


class TestGitStoreCore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init_db()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.GitStoreHandler)
        cls.port = cls.httpd.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def _post(self, path, payload, headers=None):
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", **(headers or {})},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8", "ignore") or "{}")

    def test_csrf_and_token_protection(self):
        # 1. index.html injects per-session token & sets security headers
        with urllib.request.urlopen(self.base + "/", timeout=5) as resp:
            html = resp.read().decode("utf-8")
            self.assertIn(f'<meta name="gitstore-token" content="{server.SESSION_TOKEN}" />', html)
            self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
            self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")

        # 2. Missing token -> 403
        st, _ = self._post("/api/settings", {"china_mirror": True})
        self.assertEqual(st, 403)

        # 3. Wrong token -> 403
        st, _ = self._post("/api/settings", {"china_mirror": True}, {"X-GitStore-Token": "wrong-token"})
        self.assertEqual(st, 403)

        # 4. Valid token + evil external Origin -> 403
        st, _ = self._post(
            "/api/settings",
            {"china_mirror": True},
            {"X-GitStore-Token": server.SESSION_TOKEN, "Origin": "https://evil.example"},
        )
        self.assertEqual(st, 403)

        # 5. Valid token + same-origin localhost -> 200
        st, data = self._post(
            "/api/settings",
            {"china_mirror": True},
            {"X-GitStore-Token": server.SESSION_TOKEN, "Origin": f"http://127.0.0.1:{self.port}"},
        )
        self.assertEqual(st, 200)
        self.assertTrue(data.get("china_mirror"))

    def test_install_root_self_healing(self):
        default_root = str(db.get_default_install_root())
        self.assertEqual(db.validate_or_heal_install_root(""), default_root)
        self.assertEqual(db.validate_or_heal_install_root("/Users/alice/GitStoreApps"), default_root)
        self.assertEqual(db.validate_or_heal_install_root(r"Z:\nonexistent\GitStoreApps"), default_root)

    def test_release_asset_scoring(self):
        # Tinydroid: prefer full zip over bare exe
        tiny_assets = [
            {"name": "tinydroid-v0.11.5.exe", "size_mb": 16.38, "download_url": "https://example/exe"},
            {"name": "tinydroid-v0.11.5.zip", "size_mb": 47.64, "download_url": "https://example/zip"},
            {"name": "SHA256SUMS", "size_mb": 0.01, "download_url": "https://example/sums"},
        ]
        best, _ = github_client._select_best_release_asset(tiny_assets, "windows", "tinydroid")
        self.assertEqual(best["name"], "tinydroid-v0.11.5.zip")

        # RustDesk: prefer x86_64.exe over aarch64.exe or .msi
        rd_assets = [
            {"name": "rustdesk-1.5.5-aarch64.exe", "size_mb": 20.0, "download_url": "https://example/arm"},
            {"name": "rustdesk-1.5.5-x86_64.msi", "size_mb": 25.0, "download_url": "https://example/msi"},
            {"name": "rustdesk-1.5.5-x86_64.exe", "size_mb": 25.1, "download_url": "https://example/x64"},
        ]
        best_rd, _ = github_client._select_best_release_asset(rd_assets, "windows", "rustdesk")
        self.assertEqual(best_rd["name"], "rustdesk-1.5.5-x86_64.exe")

        # KeePassXC: ignore .DIGEST files
        kp_assets = [
            {"name": "KeePassXC-2.8.0-x64.zip.DIGEST", "size_mb": 0.05, "download_url": "https://example/digest"},
            {"name": "KeePassXC-2.8.0-x64.zip", "size_mb": 35.0, "download_url": "https://example/zip"},
        ]
        best_kp, _ = github_client._select_best_release_asset(kp_assets, "windows", "keepassxc")
        self.assertEqual(best_kp["name"], "KeePassXC-2.8.0-x64.zip")

    def test_sha256_parsing_and_computation(self):
        fake_hash = "a" * 64
        self.assertEqual(installer.parse_expected_sha256(fake_hash, "foo.exe"), fake_hash)
        gnu = f"{'b' * 64}  other.zip\n{fake_hash} *foo.exe\n"
        self.assertEqual(installer.parse_expected_sha256(gnu, "foo.exe"), fake_hash)
        bsd = f"SHA256 (foo.exe) = {fake_hash.upper()}\n"
        self.assertEqual(installer.parse_expected_sha256(bsd, "foo.exe"), fake_hash)
        self.assertIsNone(installer.parse_expected_sha256(gnu, "missing.exe"))

        with tempfile.NamedTemporaryFile(delete=False) as tf:
            tf.write(b"gitstore-sha256-test")
            tmp_path = Path(tf.name)
        try:
            expected = hashlib.sha256(b"gitstore-sha256-test").hexdigest()
            self.assertEqual(installer.compute_file_sha256(tmp_path), expected)
        finally:
            tmp_path.unlink(missing_ok=True)

    def test_find_free_port(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        busy_port = sock.getsockname()[1]
        try:
            chosen = installer.find_free_port(busy_port, max_tries=20)
            self.assertNotEqual(chosen, busy_port)
            self.assertGreater(chosen, busy_port)
        finally:
            sock.close()

    def test_diagnose_log_rules(self):
        self.assertTrue(any("架构" in f["title"] for f in installer.diagnose_log("此版本的 PowerToysUserSetup-0.103.3622.0-arm64.exe 与你运行的 Windows 版本不兼容")["findings"]))
        self.assertTrue(any("端口" in f["title"] for f in installer.diagnose_log("EADDRINUSE: 8080")["findings"]))
        self.assertTrue(any("Python" in f["title"] for f in installer.diagnose_log("ModuleNotFoundError: No module named 'cv2'")["findings"]))
        self.assertTrue(any("Node" in f["title"] for f in installer.diagnose_log("EBADENGINE node 18 required")["findings"]))
        self.assertTrue(any("资源" in f["title"] for f in installer.diagnose_log("缺少 image 文件夹")["findings"]))

    def test_powertoys_suse_and_arch_hard_filtering(self):
        pt_assets = [
            {"name": "PowerToysSetup-0.103.3622.0-x64.exe", "size_mb": 301.1, "download_url": "https://example/setup-x64"},
            {"name": "PowerToysSetup-0.103.3622.0-arm64.exe", "size_mb": 295.06, "download_url": "https://example/setup-arm64"},
            {"name": "PowerToysUserSetup-0.103.3622.0-arm64.exe", "size_mb": 295.02, "download_url": "https://example/usersetup-arm64"},
            {"name": "PowerToysUserSetup-0.103.3622.0-x64.exe", "size_mb": 301.06, "download_url": "https://example/usersetup-x64"},
            {"name": "symbols-arm64.zip", "size_mb": 383.33, "download_url": "https://example/sym-arm64"},
            {"name": "symbols-x64.zip", "size_mb": 389.86, "download_url": "https://example/sym-x64"},
        ]
        best_amd64, _ = github_client._select_best_release_asset(pt_assets, "windows", "PowerToys", arch_override="AMD64", pattern="PowerToysUserSetup")
        self.assertIsNotNone(best_amd64)
        self.assertEqual(best_amd64["name"], "PowerToysUserSetup-0.103.3622.0-x64.exe")

        best_arm64, _ = github_client._select_best_release_asset(pt_assets, "windows", "PowerToys", arch_override="ARM64", pattern="PowerToysUserSetup")
        self.assertIsNotNone(best_arm64)
        self.assertEqual(best_arm64["name"], "PowerToysUserSetup-0.103.3622.0-arm64.exe")

        # Hard-reject ARM64-only asset on AMD64 PC
        arm_only = [{"name": "FooSetup-1.0-arm64.exe", "size_mb": 20.0, "download_url": "https://example/arm"}]
        best_none, _ = github_client._select_best_release_asset(arm_only, "windows", "Foo", arch_override="AMD64")
        self.assertIsNone(best_none)

        # 'studios' must not trigger 'ios' token filter
        studios_assets = [{"name": "studios-v1.0-win-x64.zip", "size_mb": 12.0, "download_url": "https://example/studios"}]
        best_st, _ = github_client._select_best_release_asset(studios_assets, "windows", "studios", arch_override="AMD64")
        self.assertIsNotNone(best_st)
        self.assertEqual(best_st["name"], "studios-v1.0-win-x64.zip")

    def test_decode_console_line_utf8_and_gbk(self):
        utf8_txt = "中文 UTF-8 日志"
        self.assertEqual(installer._decode_console_line(utf8_txt.encode("utf-8")), utf8_txt)
        gbk_txt = "此版本的 PowerToysUserSetup-arm64.exe 与你运行的 Windows 版本不兼容。"
        decoded_gbk = installer._decode_console_line(gbk_txt.encode("gbk"))
        self.assertEqual(decoded_gbk, gbk_txt)
        self.assertNotIn("\ufffd", decoded_gbk)

    def test_node_auto_selects_highest_version_over_shadowed_old(self):
        self.assertEqual(system_env._parse_version_tuple("v26.15.1"), (26, 15, 1))
        self.assertEqual(system_env._parse_version_tuple("v14.16.1"), (14, 16, 1))
        self.assertGreater(
            system_env._parse_version_tuple("v26.15.1"),
            system_env._parse_version_tuple("v14.16.1"),
        )
        old_node = r"C:\nvm4w\nodejs\node.exe"
        new_node = r"C:\Program Files\nodejs\node.exe"

        def fake_quick(cmd, timeout=3.0):
            return "v14.16.1" if cmd[0] == old_node else "v26.15.1"

        with mock.patch("backend.system_env._candidate_tool_paths", return_value=[old_node, new_node]), \
             mock.patch("backend.system_env.shutil.which", return_value=old_node), \
             mock.patch("backend.system_env._run_quick", side_effect=fake_quick):
            res = system_env._detect_tool("node", ["-v"])
            self.assertTrue(res["installed"])
            self.assertEqual(res["version"], "v26.15.1")
            self.assertEqual(res["path"], new_node)
            self.assertIn("v14.16.1", res.get("shadowed_by", ""))

    def test_winget_up_to_date_recognition(self):
        self.assertTrue(installer._is_winget_up_to_date(2316632107, []))
        self.assertTrue(installer._is_winget_up_to_date(1, ["找不到可用的升级。"]))
        self.assertFalse(installer._is_winget_up_to_date(1, ["下载失败"]))
        self.assertTrue(
            any("最新" in f["title"] for f in installer.diagnose_log("返回码 2316632107 找不到可用的升级")["findings"])
        )

    def test_resolve_app_cwd_preserves_project_dir_for_node_and_venv(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            sub = root / "sub"
            sub.mkdir()
            exe_in_sub = sub / "app.exe"
            exe_in_sub.write_bytes(b"MZ")

            ext_dir = Path(tempfile.gettempdir())
            # git_node with external npm.cmd must keep install_dir as cwd
            node_app = {
                "install_type": "git_node",
                "install_dir": str(root),
                "meta": {"work_dir": str(root)},
            }
            self.assertEqual(
                installer._resolve_app_cwd(node_app, f'"{ext_dir / "npm.cmd"}" start'),
                str(root),
            )
            # git_python_venv must keep install_dir as cwd
            py_app = {
                "install_type": "git_python_venv",
                "install_dir": str(root),
                "meta": {"work_dir": str(root)},
            }
            self.assertEqual(
                installer._resolve_app_cwd(py_app, f'"{exe_in_sub}" main.py'),
                str(root),
            )
            # release_binary inside install_dir/sub/app.exe must switch cwd to sub
            bin_app = {
                "install_type": "release_binary",
                "install_dir": str(root),
                "meta": {"work_dir": str(root)},
            }
            self.assertEqual(
                installer._resolve_app_cwd(bin_app, f'"{exe_in_sub}"'),
                str(sub),
            )

    def test_diagnose_log_no_false_positive_on_2026_timestamp(self):
        log = (
            "npm error code ENOENT\n"
            "npm error path C:\\Program Files\\nodejs\\package.json\n"
            "npm error A complete log of this run can be found in: "
            "C:\\Users\\zj\\AppData\\Local\\npm-cache\\_logs\\2026-12-31T07_00_55_702Z-debug-0.log"
        )
        findings = installer.diagnose_log(log)["findings"]
        self.assertFalse(any("Node.js 版本过旧" in f["title"] for f in findings))
        self.assertTrue(any("package.json" in f["title"] for f in findings))

    def test_inspect_node_mcp_meta_and_diagnose_build(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            pkg = {
                "name": "rea-agents",
                "mcpName": "io.github.morluto/rea",
                "bin": {"rea": "scripts/rea.mjs"},
                "scripts": {"start": "node scripts/rea.mjs mcp", "build:cached": "echo build"},
            }
            (root / "package.json").write_text(json.dumps(pkg), encoding="utf-8")
            meta = installer._inspect_node_project_meta(
                root, "rea", {"tools": {"node": {"path": r"C:\Program Files\nodejs\node.exe"}}}
            )
            self.assertEqual(meta.get("app_kind"), "mcp_cli")
            self.assertTrue(meta.get("needs_build"))
            self.assertEqual(meta.get("build_script"), "build:cached")
            parsed_cfg = json.loads(meta.get("mcp_config_snippet", "{}"))
            self.assertIn("mcpServers", parsed_cfg)
            self.assertIn("rea", parsed_cfg["mcpServers"])

        msg = "REA's compiled runtime is missing. Run `npm ci && npm run build:cached` to build REA"
        findings = installer.diagnose_log(msg)["findings"]
        self.assertTrue(any("编译构建" in f["title"] for f in findings))
        self.assertFalse(any("压缩包选错" in f["title"] for f in findings))

    def test_npm_prebuilt_sandbox_meta_and_nvmrc_diagnose(self):
        self.assertEqual(
            installer._is_publishable_npm_cli({"name": "rea-agents", "bin": {"rea": "scripts/rea.mjs"}}),
            "rea-agents",
        )
        self.assertIsNone(
            installer._is_publishable_npm_cli({"name": "priv-tool", "private": True, "bin": {"p": "cli.js"}})
        )
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            (root / "package.json").write_text(
                json.dumps({"name": "gitstore-sandbox", "private": True, "dependencies": {"rea-agents": "^7.2.0"}}),
                encoding="utf-8",
            )
            pkg_dir = root / "node_modules" / "rea-agents"
            pkg_dir.mkdir(parents=True)
            (pkg_dir / "package.json").write_text(
                json.dumps({
                    "name": "rea-agents",
                    "version": "7.2.0",
                    "mcpName": "io.github.morluto/rea",
                    "bin": {"rea": "scripts/rea.mjs"},
                    "scripts": {"start": "node scripts/rea.mjs mcp"},
                }),
                encoding="utf-8",
            )
            meta = installer._inspect_node_project_meta(
                root, "rea", {"tools": {"node": {"path": r"C:\Program Files\nodejs\node.exe"}}}
            )
            self.assertTrue(meta.get("is_prebuilt_npm"))
            self.assertFalse(meta.get("needs_build"))
            self.assertEqual(meta.get("app_kind"), "mcp_cli")
            cfg = json.loads(meta.get("mcp_config_snippet", "{}"))
            self.assertIn("node_modules", cfg["mcpServers"]["rea"]["args"][0])

        nvmrc_log = "This REA source loader requires the Node.js version pinned in .nvmrc; run nvm use"
        self.assertTrue(any(".nvmrc" in f["title"] for f in installer.diagnose_log(nvmrc_log)["findings"]))

    def test_paths_dev_and_frozen(self):
        repo_root = Path(__file__).resolve().parent.parent
        # Dev mode
        self.assertFalse(paths.is_frozen())
        self.assertEqual(paths.get_bundle_dir(), repo_root)
        self.assertEqual(paths.get_user_data_dir(), repo_root / "data")
        self.assertEqual(paths.find_python_executable(), sys.executable)

        # Frozen mode simulation
        with tempfile.TemporaryDirectory() as td:
            meipass = Path(td).resolve()
            fake_exe = meipass / "GitStore.exe"
            with mock.patch.object(sys, "frozen", True, create=True), \
                 mock.patch.object(sys, "_MEIPASS", str(meipass), create=True), \
                 mock.patch.object(sys, "executable", str(fake_exe)):
                self.assertTrue(paths.is_frozen())
                self.assertEqual(paths.get_bundle_dir(), meipass)
                user_dir = paths.get_user_data_dir().resolve()
                with self.assertRaises(ValueError):
                    user_dir.relative_to(meipass)
                py_found = paths.find_python_executable()
                if py_found is not None:
                    self.assertNotEqual(str(Path(py_found).resolve()).lower(), str(fake_exe.resolve()).lower())

    def test_open_url_endpoint_security(self):
        # Missing CSRF token -> 403
        st, _ = self._post("/api/open-url", {"url": "https://github.com/rustdesk/rustdesk"})
        self.assertEqual(st, 403)

        auth_headers = {
            "X-GitStore-Token": server.SESSION_TOKEN,
            "Origin": f"http://127.0.0.1:{self.port}",
        }
        # Reject dangerous schemes
        for bad_url in ("javascript:alert(1)", "file:///C:/Windows/win.ini", "data:text/html,hi", ""):
            st, _ = self._post("/api/open-url", {"url": bad_url}, auth_headers)
            self.assertEqual(st, 400)

        # Allow valid https URL
        with mock.patch("server.webbrowser.open", return_value=True) as m_open:
            st, data = self._post("/api/open-url", {"url": "https://github.com/rustdesk/rustdesk"}, auth_headers)
            self.assertEqual(st, 200)
            self.assertTrue(data.get("ok"))
            m_open.assert_called_once_with("https://github.com/rustdesk/rustdesk")


if __name__ == "__main__":
    unittest.main()

"""部署模板与发布后核验的离线门禁。"""

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "deploy"
SETUP = DEPLOY / "scripts/setup_ubuntu22_2c2g.sh"
VERIFY = DEPLOY / "scripts/verify_release.py"
NGINX = DEPLOY / "nginx/keymind.conf"
UNIT = DEPLOY / "systemd/keymind.service"
ENV = DEPLOY / "env.example"


class TemplateTests(unittest.TestCase):
    def test_kit_files_and_placeholders(self):
        for path in (DEPLOY / "README.md", NGINX, UNIT, ENV, SETUP, VERIFY):
            self.assertTrue(path.is_file(), path.name)
        for path in DEPLOY.rglob("*"):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            with self.subTest(file=path.relative_to(ROOT)):
                data = path.read_text(encoding="utf-8")
                addresses = re.findall(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])", data)
                # 此套件只需本机回环。失败时不把匹配内容写进 CI 日志。
                self.assertTrue(all(ip == "127.0.0.1" for ip in addresses), "非回环地址")
                for pattern in (
                    r"\bi-[a-z0-9]{8,}\b",
                    r"\b(?:sk-|AKIA|LTAI|ghp_)[\w-]{8,}",
                    r"-----BEGIN [\w ]*PRIVATE KEY-----",
                    r"\b[\w-]+\.(?:com|cn|net|org|io|cloud|dev|site|xyz)\b",
                    (
                        r"(?m)^[ \t]*(?:export[ \t]+)?\w*(?:API_KEY|PASSWORD|TOKEN|SECRET)[ \t]*=[ \t]*"
                        r"(?!(?:<\w+>|\"\"|'')?[ \t]*$)\S+"
                    ),
                ):
                    self.assertFalse(
                        bool(re.search(pattern, data, re.IGNORECASE | re.ASCII)),
                        "疑似标识或凭据",
                    )

    def test_server_note_ignored_and_untracked(self):
        note = ".local/ecs-server.md"
        subprocess.run(["git", "check-ignore", "-q", "--", note], cwd=ROOT, check=True)
        tracked = subprocess.check_output(["git", "ls-files", "--", note], cwd=ROOT)
        self.assertEqual(tracked, b"")

    def test_nginx_routes(self):
        self.assertTrue(NGINX.is_file())
        config = re.sub(r"#.*", "", NGINX.read_text(encoding="utf-8"))

        def block(name):
            match = re.search(re.escape(name) + r"\s*\{([^{}]*)\}", config)
            self.assertIsNotNone(match, name)
            return {line.strip() for line in match[1].split(";")}

        upstream = block("upstream keymind_app")
        self.assertIn("server 127.0.0.1:8788", upstream)
        self.assertTrue(any(re.fullmatch(r"keepalive [1-9]\d*", s) for s in upstream))
        self.assertIn("listen 80;", config)
        self.assertRegex(config, r"return 30[18] https://<DOMAIN>\$request_uri;")
        self.assertIn("listen 443 ssl http2;", config)
        self.assertIn("server_name <DOMAIN>;", config)
        self.assertIn("client_max_body_size 2m;", config)
        self.assertIn("ssl_certificate ", config)
        self.assertIn("ssl_certificate_key ", config)
        self.assertIn("return 404", block("location ^~ /api/v1/dev/"))
        self.assertIn("return 404", block(r"location ~ /\.(?!well-known)"))

        sse = block("location = /api/v1/ag-ui/run")
        ws = block("location = /api/v1/voice/stream")
        default = block("location /")
        shared = {
            "proxy_pass http://keymind_app",
            "proxy_http_version 1.1",
            "proxy_set_header Host $http_host",
            "proxy_set_header X-Forwarded-Proto $scheme",
        }
        self.assertFalse(shared - (sse & ws & default))
        self.assertFalse(
            {
                'proxy_set_header Connection ""',
                "proxy_buffering off",
                "proxy_cache off",
                "gzip off",
                "chunked_transfer_encoding on",
                "proxy_read_timeout 180s",
            }
            - sse
        )
        self.assertFalse(
            {
                "proxy_set_header Upgrade $http_upgrade",
                'proxy_set_header Connection "upgrade"',
                "proxy_read_timeout 120s",
                "proxy_send_timeout 120s",
            }
            - ws
        )
        self.assertIn("proxy_set_header Range $http_range", default)
        self.assertNotRegex(
            config,
            r"(?i)proxy_hide_header\s+(Accept-Ranges|Cache-Control|X-Content-Type-Options)",
        )

    def test_single_worker_sandbox(self):
        self.assertTrue(UNIT.is_file())
        lines = UNIT.read_text(encoding="utf-8").splitlines()
        for setting in (
            "User=keymind",
            "Group=keymind",
            "EnvironmentFile=/etc/keymind/keymind.env",
            "MemoryHigh=1200M",
            "MemoryMax=1536M",
            "CPUQuota=150%",
            "TasksMax=128",
            "LimitNOFILE=4096",
            "ProtectSystem=strict",
            "ProtectHome=true",
            "PrivateTmp=true",
            "NoNewPrivileges=true",
            "Restart=on-failure",
            "RestartSec=3",
            "TimeoutStopSec=20",
        ):
            self.assertIn(setting, lines)
        self.assertEqual(
            [line for line in lines if line.startswith("ReadWritePaths=")],
            ["ReadWritePaths=/var/lib/keymind/feedback /var/cache/keymind/vectors"],
        )
        self.assertEqual(
            [line for line in lines if line.startswith("ExecStart=")],
            [
                (
                    "ExecStart=/opt/keymind/current/.venv/bin/uvicorn backend.composition:app "
                    "--host 127.0.0.1 --port 8788 --workers 1 --no-access-log"
                )
            ],
        )

    def test_startup_checks(self):
        unit = UNIT.read_text(encoding="utf-8")
        checks = [line for line in unit.splitlines() if line.startswith("ExecStartPre=")]
        for guard in (
            '"${KEYMIND_VOICE_LOG}" = 0',
            '"${KEYMIND_SNAPSHOT_DIR}" = /srv/keymind/releases',
            "frontend/dist/index.html",
            "<CHANGE_ME>",
        ):
            self.assertTrue(any(guard in line for line in checks), guard)

    def test_env_defaults(self):
        self.assertTrue(ENV.is_file())
        data = ENV.read_text(encoding="utf-8")
        entries = [
            line.split("=", 1) for line in data.splitlines() if line and not line.startswith("#")
        ]
        env = dict(entries)
        self.assertEqual(len(entries), len(env))
        self.assertEqual(env["KEYMIND_SNAPSHOT_DIR"], "/srv/keymind/releases")
        self.assertEqual(env["KEYMIND_VECTOR_CACHE"], "/var/cache/keymind/vectors")
        self.assertEqual(env["KEYMIND_VOICE_LOG"], "0")
        self.assertEqual(env["KEYMIND_VOICE"], "1")
        self.assertEqual(env["KEYMIND_ASR_PROVIDER"], "dashscope")
        self.assertEqual(env["KEYMIND_ASR_MODEL"], "qwen-audio-3.1-asr-flash-streaming")
        for key in (
            "KEYMIND_API_KEY",
            "KEYMIND_MODEL",
            "KEYMIND_MODEL_URL",
            "KEYMIND_EMBEDDING_MODEL",
            "DASHSCOPE_API_KEY",
        ):
            self.assertTrue(bool(re.fullmatch(r"<[A-Z_]+>", env[key])), key)
        self.assertFalse("sk-" in data)


def find_bash():
    # Windows 的 bash 可能只是未安装 Linux 发行版的 WSL 启动器。
    git = shutil.which("git")
    if os.name == "nt" and git:
        git_bash = Path(git).resolve().parents[1] / "bin/bash.exe"
        if git_bash.is_file():
            return str(git_bash)
    return shutil.which("bash")


class BootstrapTests(unittest.TestCase):
    def test_host_guardrails(self):
        self.assertTrue(SETUP.is_file())
        script = SETUP.read_text(encoding="utf-8")
        for value in (
            "set -euo pipefail",
            "--dry-run",
            "--with-deadsnakes",
            "--enable-ufw",
            "/swapfile",
            "swapon",
            "/etc/fstab",
            "vm.swappiness=10",
            "nginx",
            "ufw",
            "curl",
            "logrotate",
            "python3.12",
            "python3.12-venv",
            "SystemMaxUse=300M",
            "sshd",
            "22/tcp",
            "80/tcp",
            "443/tcp",
            "--system",
            "--no-create-home",
            "/opt/keymind",
            "/etc/keymind",
            "/srv/keymind/releases",
            "2750",
            "/var/lib/keymind/feedback",
            "/var/cache/keymind/vectors",
        ):
            with self.subTest(value=value):
                self.assertIn(value, script)
        self.assertRegex(script, r"dd [^\n]*of=/swapfile [^\n]*bs=1M count=2048\b")

    def test_bash_syntax_and_dry_run(self):
        self.assertTrue(SETUP.is_file())
        bash = find_bash()
        if not bash:
            self.skipTest("本机未安装 Bash")
        path = SETUP.relative_to(ROOT).as_posix()
        for args in (
            ["-n", path],
            [path, "--dry-run"],
            [path, "--dry-run", "--enable-ufw", "--with-deadsnakes"],
        ):
            with self.subTest(args=args):
                result = subprocess.run(
                    [bash, *args], cwd=ROOT, capture_output=True, timeout=15, check=False
                )
                self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))


FEATURES = "/api/v1/features"
TRACES = "/api/v1/dev/voice-traces"


class ReleaseHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        status, headers, body = self.server.responses[self.path]
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)


class VerifyReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), ReleaseHandler)
        cls.addClassCleanup(cls.server.server_close)
        thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(cls.server.shutdown)

    def setUp(self):
        self.features = {
            "simulatedCatalog": False,
            "voiceLog": False,
            "catalogRevision": "r001",
            "voice": True,
            "voiceMode": "cloud",
        }
        self.headers = {"Content-Type": "application/json", "Cache-Control": "no-store"}
        self.server.responses = {
            TRACES: (404, {}, b""),
            "/": (200, {"Content-Type": "text/html; charset=utf-8"}, b"<html></html>"),
        }

    def verify(self, *args, errors=()):
        self.assertTrue(VERIFY.is_file())
        self.server.responses.setdefault(
            FEATURES, (200, self.headers, json.dumps(self.features).encode())
        )
        result = subprocess.run(
            [
                sys.executable,
                "-X",
                "utf8",
                str(VERIFY),
                "--base-url",
                f"http://127.0.0.1:{self.server.server_port}/",
                *args,
            ],
            capture_output=True,
            check=False,
            encoding="utf-8",
            timeout=15,
        )
        output = result.stdout + result.stderr
        self.assertNotIn("Traceback", output)
        self.assertEqual(result.returncode, 1 if errors else 0, output)
        for error in errors or ("通过",):
            self.assertIn(error, output)

    def test_production(self):
        self.headers["Cache-Control"] = "private, NO-STORE"
        self.verify(
            "--expected-revision",
            "r001",
            "--expect-voice-mode",
            "cloud",
            "--timeout",
            "2",
        )

    def test_simulated_catalog(self):
        self.features["simulatedCatalog"] = True
        self.verify(errors=("simulatedCatalog",))

    def test_voice_log(self):
        self.features["voiceLog"] = True
        self.verify(errors=("voiceLog",))

    def test_revision_mismatch(self):
        self.verify("--expected-revision", "r002", errors=("catalogRevision",))

    def test_invalid_revision(self):
        for revision in ("", "sample-001", None):
            with self.subTest(revision=revision):
                self.server.responses.pop(FEATURES, None)
                self.features["catalogRevision"] = revision
                self.verify(errors=("catalogRevision",))

    def test_dev_exposed(self):
        self.server.responses[TRACES] = (200, {}, b"[]")
        self.verify(errors=(TRACES, "404"))

    def test_missing_no_store(self):
        del self.headers["Cache-Control"]
        self.verify(errors=("no-store",))

    def test_disabled_voice(self):
        self.features.update(voice=False, voiceMode=None)
        self.verify("--expect-voice-mode", "none")

    def test_voice_mode_mismatch(self):
        self.verify("--expect-voice-mode", "local", errors=("voiceMode",))

    def test_all_errors_and_strict_booleans(self):
        self.features.update(simulatedCatalog=0, voiceLog="false")
        self.headers["Cache-Control"] = "x-no-store"
        self.server.responses[TRACES] = (403, {}, b"")
        self.server.responses["/"] = (200, {"Content-Type": "text/plain"}, b"ok")
        self.verify(errors=("simulatedCatalog", "voiceLog", "no-store", TRACES, "HTML"))

    def test_malformed_json_and_failed_homepage(self):
        self.server.responses[FEATURES] = (200, self.headers, b"{")
        self.server.responses["/"] = (503, {}, b"")
        self.verify(errors=("JSON", "503"))

    def test_no_redirect_to_false_success(self):
        self.server.responses[FEATURES] = (500, self.headers, b"{}")
        self.server.responses["/"] = (302, {"Location": TRACES}, b"")
        self.verify(errors=("500", "302"))

"""Build, start and seed an isolated local copy of Atelier MDM."""

import argparse
import hashlib
import os
import subprocess
import time
import webbrowser
from urllib.request import ProxyHandler, build_opener

from init_env import ROOT, create_env


ENV_FILE = ROOT / ".env.team"
PROJECT = "atelier-team-" + hashlib.sha256(os.fsencode(os.path.normcase(ROOT))).hexdigest()[:10]
SEED = (
    "from django.core.management import call_command; from core.models import Organization\n"
    "if not Organization.objects.exists(): call_command('seed_demo', presentation_code='SHOW-001', role_accounts=True)"
)


def wait_for_services(url, mail_url, timeout=60):
    opener = build_opener(ProxyHandler({}))
    deadline = time.monotonic() + timeout
    checks = {
        "Django": url + "/health/",
        "Workspace": url + "/workspace",
        "Catalog API": url + "/api/public/catalog/",
        "Mailpit": mail_url + "/api/v1/info",
    }
    for service, endpoint in checks.items():
        while time.monotonic() < deadline:
            try:
                with opener.open(endpoint, timeout=3) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(1)
        else:
            raise RuntimeError(f"{service} did not respond at {endpoint}. Run the logs command.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", nargs="?", choices=("start", "stop", "check", "logs"), default="start")
    parser.add_argument("--port", type=int, default=8082)
    parser.add_argument("--mail-port", type=int, default=8026)
    parser.add_argument("--open", action="store_true", help="Open Workspace in the default browser after startup.")
    args = parser.parse_args()
    if any(not 1024 <= port <= 65535 for port in (args.port, args.mail_port)) or args.port == args.mail_port:
        parser.error("Choose different site and mail ports between 1024 and 65535.")
    if args.action == "start" and not ENV_FILE.exists():
        create_env(ENV_FILE)
    if not ENV_FILE.exists():
        parser.error("Run start first to create .env.team.")

    local_keys = {
        line.split("=", 1)[0].strip()
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    }
    environment = {key: value for key, value in os.environ.items() if key not in local_keys}
    url = f"http://localhost:{args.port}"
    mail_url = f"http://localhost:{args.mail_port}"
    environment.update(
        ATELIER_TEAM_PROJECT=PROJECT,
        ATELIER_TEAM_PORT=str(args.port),
        ATELIER_MAIL_PORT=str(args.mail_port),
        PUBLIC_BASE_URL=url,
        CSRF_TRUSTED_ORIGINS=url,
        DEBUG="1",
        CADDY_CONFIG="./infra/Caddyfile.dev",
        REQUIRE_MFA="0",
        AV_REQUIRED="0",
    )
    compose_command = [
        "docker", "compose", "-p", PROJECT, "--env-file", str(ENV_FILE),
        "-f", "compose.yaml", "-f", "compose.team.yaml", "-f", "compose.demo-mail.yaml",
    ]

    def compose(*command, timeout=None):
        subprocess.run([*compose_command, *command], cwd=ROOT, env=environment, check=True, timeout=timeout)

    try:
        if args.action == "stop":
            compose("stop")
        elif args.action == "check":
            wait_for_services(url, mail_url, timeout=8)
            print(f"Workspace, catalog and demo inbox are responding: {url}/workspace · {mail_url}")
        elif args.action == "logs":
            compose("logs", "--tail", "80", "backend", "frontend", "gateway", "mailpit")
        else:
            engine = subprocess.run(["docker", "info", "--format", "{{.OSType}}"], capture_output=True, text=True)
            if engine.returncode or engine.stdout.strip() != "linux":
                raise RuntimeError("Start Docker with Linux containers, then retry.")
            try:
                compose("build", "storage", "storage-init")
            except subprocess.CalledProcessError:
                print("Storage image build failed. Retrying once.", flush=True)
                time.sleep(2)
                compose("build", "storage", "storage-init")
            compose("build", "backend", "frontend")
            compose("up", "-d", "--wait", "--wait-timeout", "120", "db", "redis", "storage", "mailpit")
            compose("run", "--rm", "--no-deps", "storage-init", timeout=180)
            compose("run", "--rm", "--no-deps", "migrate", timeout=180)
            compose("run", "--rm", "--no-deps", "backend", "python", "manage.py", "shell", "-c", SEED, timeout=180)
            compose("up", "-d", "--no-deps", "backend", "frontend", "worker", "beat", "gateway")
            wait_for_services(url, mail_url)
            print(f"Atelier MDM is ready: {url}/workspace")
            print("Demo login: owner@atelier.test. Password: DEMO_PASSWORD in .env.team.")
            print(f"Demo inbox: {mail_url}")
            if args.open:
                webbrowser.open(f"{url}/workspace")
    except FileNotFoundError:
        parser.exit(1, "Docker is unavailable. Install or start Docker and retry.\n")
    except (subprocess.SubprocessError, RuntimeError) as error:
        parser.exit(1, f"Local Atelier setup did not finish: {error}\n")


if __name__ == "__main__":
    main()

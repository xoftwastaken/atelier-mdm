"""Build, start and seed an isolated local copy of Atelier MDM."""

import argparse
import hashlib
import os
import socket
import subprocess
import time
import webbrowser
from urllib.request import ProxyHandler, build_opener

from init_env import ROOT, create_env


ENV_FILE = ROOT / ".env.team"
PORT_FILE = ROOT / ".atelier-local-ports"
DEFAULT_PORTS = (8082, 8026)
PROJECT = "atelier-team-" + hashlib.sha256(os.fsencode(os.path.normcase(ROOT))).hexdigest()[:10]
SEED = (
    "from django.core.management import call_command; from core.models import Organization\n"
    "if not Organization.objects.exists(): call_command('seed_demo', presentation_code='SHOW-001', role_accounts=True)"
)


def usable_port(port):
    return 1024 <= port <= 65535


def saved_ports():
    if PORT_FILE.is_file():
        try:
            ports = tuple(map(int, PORT_FILE.read_text(encoding="ascii").split()))
            if len(ports) == 2 and ports[0] != ports[1] and all(map(usable_port, ports)):
                return ports
        except (ValueError, OSError):
            pass
    return DEFAULT_PORTS


def port_is_free(port):
    with socket.socket() as listener:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            listener.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def choose_ports(requested, preferred, running):
    reserved = {port for port in requested if port is not None}
    chosen = []
    for label, explicit, default, active in zip(("Workspace", "Mailpit"), requested, preferred, running):
        if explicit is not None:
            if explicit != active and not port_is_free(explicit):
                raise RuntimeError(f"{label} port {explicit} is busy. Choose another port or omit the option.")
            chosen.append(explicit)
            continue
        reserved.update(chosen)
        if active is not None and active not in reserved:
            chosen.append(active)
            continue
        free = next((p for p in range(default, min(default + 32, 65536))
                     if p not in reserved and p not in running and port_is_free(p)), None)
        if free is None:
            raise RuntimeError(f"No free {label} port near {default}. Specify a free port.")
        if free != default:
            print(f"{label} port {default} is unavailable. Using {free} instead.", flush=True)
        chosen.append(free)
    return tuple(chosen)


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
    parser.add_argument("--port", type=int)
    parser.add_argument("--mail-port", type=int)
    parser.add_argument("--open", action="store_true", help="Open Workspace and Mailpit after startup.")
    args = parser.parse_args()
    requested = (args.port, args.mail_port)
    specified = [port for port in requested if port is not None]
    if any(not usable_port(port) for port in specified) or len(set(specified)) != len(specified):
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
    preferred = saved_ports()
    port, mail_port = (explicit or default for explicit, default in zip(requested, preferred))
    environment.update(
        ATELIER_TEAM_PROJECT=PROJECT,
        ATELIER_TEAM_PORT=str(port),
        ATELIER_MAIL_PORT=str(mail_port),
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

    def published_port(service, container_port):
        result = subprocess.run(
            [*compose_command, "port", service, container_port],
            cwd=ROOT, env=environment, capture_output=True, text=True, timeout=20,
        )
        address = result.stdout.strip()
        if result.returncode == 0 and address.startswith("127.0.0.1:"):
            return int(address.rsplit(":", 1)[1])
        return None

    try:
        if args.action == "start":
            engine = subprocess.run(
                ["docker", "info", "--format", "{{.OSType}}"],
                capture_output=True, text=True, timeout=20,
            )
            if engine.returncode or engine.stdout.strip() != "linux":
                raise RuntimeError("Start Docker with Linux containers, then retry.")
        if args.action in {"start", "check"}:
            running = (published_port("gateway", "80"), published_port("mailpit", "8025"))
            if args.action == "start":
                port, mail_port = choose_ports(requested, preferred, running)
                environment.update(ATELIER_TEAM_PORT=str(port), ATELIER_MAIL_PORT=str(mail_port))
            else:
                if None in running:
                    raise RuntimeError("This copy is not running. Run start first.")
                if any(explicit is not None and explicit != active for explicit, active in zip(requested, running)):
                    raise RuntimeError("These ports do not match this running copy. Run check without port options.")
                port, mail_port = running
            url = f"http://localhost:{port}"
            mail_url = f"http://localhost:{mail_port}"
            environment.update(PUBLIC_BASE_URL=url, CSRF_TRUSTED_ORIGINS=url)
        if args.action == "stop":
            compose("stop")
        elif args.action == "check":
            wait_for_services(url, mail_url, timeout=8)
            print(f"Workspace, catalog and demo inbox are responding: {url}/workspace · {mail_url}")
        elif args.action == "logs":
            compose("logs", "--tail", "80", "backend", "frontend", "gateway", "mailpit")
        else:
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
            PORT_FILE.write_text(f"{port} {mail_port}\n", encoding="ascii")
            print(f"Atelier MDM is ready: {url}/workspace")
            print("Demo login: owner@atelier.test. Password: DEMO_PASSWORD in .env.team.")
            print(f"Demo inbox: {mail_url}")
            if args.open:
                for address in (f"{url}/workspace", mail_url):
                    if not webbrowser.open_new_tab(address):
                        print(f"Open in your browser: {address}")
    except FileNotFoundError:
        parser.exit(1, "Docker is unavailable. Install or start Docker and retry.\n")
    except (subprocess.SubprocessError, RuntimeError, OSError) as error:
        parser.exit(1, f"Local Atelier setup did not finish: {error}\n")


if __name__ == "__main__":
    main()

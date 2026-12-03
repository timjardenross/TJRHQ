"""Store ONE third-party API key (for example a Transport for NSW or Transport Victoria open-data key) in the platform's Infisical, without the value ever
appearing in chat, a process argument, the environment, a log or the repository.

Run by the key's owner on this host:   tools/ops/store_third_party_secret.sh TFNSW_OPEN_DATA_API_KEY
The value is read from the terminal with echo off (or from a file or pipe on standard input; never use `echo key |`, which lands in shell history: use `read -rs V; printf %s "$V" |` or a mode-600 file), sent once over the local Infisical API to the folder
/third-party-keys (prod), and dropped. Nothing but the name, the length and the HTTP status is printed. An existing secret is never overwritten unless
--replace is given. Using a stored key is a separate, per-source step: the consuming service's launcher reads the named secret into its own process
environment (as router_launcher.py does for the Gemini key); nothing is injected into other services."""
import argparse
import getpass
import json
import os
import re
import sys
import urllib.error
import urllib.request

NAME = re.compile(r"^[A-Z][A-Z0-9_]{2,63}$")
FOLDER = "/third-party-keys"


def _call(domain: str, token: str, method: str, path: str, body: dict | None = None) -> int:
    return _call_full(domain, token, method, path, body)[0]


def _call_full(domain: str, token: str, method: str, path: str, body: dict | None = None) -> tuple[int, str]:
    request = urllib.request.Request(domain.rstrip("/") + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=20) as resp:  # nosec B310 - the local Infisical address from the host's own configuration
            return resp.status, ""
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, exc.read().decode("utf-8", "replace")[:300]
        except Exception:  # noqa: BLE001 - the status alone is enough
            return exc.code, ""


def store(name: str, value: str, *, domain: str, token: str, project: str, environment: str = "prod", replace: bool = False) -> str:
    """'stored', 'exists' or an error word. The value is used only to build the request body."""
    if not NAME.match(name):
        return "bad name"
    if not value or "\n" in value or len(value) < 8 or len(value) > 4096:
        return "bad value"
    base = {"workspaceId": project, "environment": environment}
    _call(domain, token, "POST", "/v1/folders", {**base, "name": FOLDER.strip("/"), "path": "/"})          # exists already: any answer is fine
    body = {**base, "secretPath": FOLDER, "secretValue": value, "type": "shared"}
    status, text = _call_full(domain, token, "POST", f"/v3/secrets/raw/{name}", body)
    if status in (200, 201):
        return "stored"
    if replace:
        status = _call(domain, token, "PATCH", f"/v3/secrets/raw/{name}", body)
        return "stored" if status in (200, 201) else f"error {status}"
    return "exists" if status == 409 or (status == 400 and "exist" in text.lower()) else f"error {status}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--replace", action="store_true")
    args = ap.parse_args()
    if not NAME.match(args.name):
        print("name must be UPPER_SNAKE_CASE, 3-64 characters")
        return 2
    value = getpass.getpass(f"Value for {args.name} (hidden): ") if sys.stdin.isatty() else sys.stdin.readline().strip()
    result = store(args.name, value, domain=os.environ["DOMAIN"], token=os.environ["INFISICAL_TOKEN"], project=os.environ["PROJECT_ID"],
                   environment=os.environ.get("ENVIRONMENT", "prod"), replace=args.replace)
    print(f"{args.name}: {result} (length {len(value)}; folder {FOLDER}; value not displayed)")
    return 0 if result == "stored" else 1


if __name__ == "__main__":
    sys.exit(main())

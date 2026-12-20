"""High-resolution screenshots of a running SentinelOps dashboard.

Runs on the control plane inside the Playwright image (see shoot.sh), against the
frontend container directly: Caddy only lets the admin network in. Signs in
with the bootstrap admin from /opt/sentinelops/.env; the password is read here
and never printed.
"""
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = sys.argv[1].rstrip("/")
OUT = Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=True)

env = dict(
    line.split("=", 1)
    for line in Path("/env/.env").read_text().splitlines()
    if "=" in line and not line.startswith("#")
)
EMAIL = env["BOOTSTRAP_ADMIN_EMAIL"].strip().strip('"')
PASSWORD = env["BOOTSTRAP_ADMIN_PASSWORD"].strip().strip('"')
HDR = {"X-Requested-With": "SentinelOps"}

with sync_playwright() as p:
    browser = p.chromium.launch()
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
    page = ctx.new_page()

    page.goto(BASE + "/")
    page.wait_for_load_state("networkidle")
    page.screenshot(path=str(OUT / "00-sign-in.png"))

    r = ctx.request.post(BASE + "/api/v1/auth/login", data={"email": EMAIL, "password": PASSWORD}, headers=HDR)
    if not r.ok:
        sys.exit(f"login failed: {r.status}")

    servers = {s["name"]: s["id"] for s in ctx.request.get(BASE + "/api/v1/servers?limit=100").json()["items"]}
    incidents = ctx.request.get(BASE + "/api/v1/incidents?limit=10").json()["items"]
    print("servers:", sorted(servers))

    shots = [("01-fleet", "/"), ("02-alerts", "/alerts"), ("03-incidents", "/incidents")]
    for i, inc in enumerate(incidents[:2]):
        shots.append((f"04-incident-{i + 1}", f"/incidents/{inc['id']}"))
    for name in sorted(servers):
        sid = servers[name]
        if name == "control-plane":
            continue
        shots += [
            (f"05-{name}-metrics", f"/servers/{sid}"),
            (f"06-{name}-security", f"/servers/{sid}?tab=security"),
            (f"07-{name}-logs", f"/servers/{sid}?tab=logs"),
            (f"08-{name}-recovery", f"/servers/{sid}?tab=recovery"),
            (f"10-{name}-agent", f"/agents/{sid}"),
        ]
    shots += [("09-agents", "/agents"), ("11-security", "/security"), ("12-audit", "/audit"),
              ("13-alert-rules", "/alerts/rules")]

    for name, path in shots:
        page.goto(BASE + path)
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(2500)  # charts animate in
        page.screenshot(path=str(OUT / f"{name}.png"), full_page=True)
        print("shot", name)
    browser.close()

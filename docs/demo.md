# Demo scenarios

Six short walkthroughs that show what the platform does. Each takes a minute or two.

**Locally (Windows):** run `start-sentinelops.bat`. It starts the stack, adds a demo fleet
of five servers through the real agent API, monitors your own computer, and prints the
admin's email and password.
**Any OS:** `docker compose up -d`, then
`python scripts/seed_demo.py --api http://127.0.0.1:8080 --password <BOOTSTRAP_ADMIN_PASSWORD>`.

The demo fleet:

| Server | What happens |
|---|---|
| web-1 | A brute-force attempt from `203.0.113.7`; `authorized_keys` changes |
| web-2 | A new listening port 4444 (`nc`); `shop-api.service` fails a minute after start |
| web-3 | Stopped reporting 20 minutes ago |
| payments-db | Disk at 91%; lost 37 snapshots during an earlier outage |
| cache-1 | Registered, but its agent was never installed |

## 1. What needs a look, out of the whole fleet

1. **Fleet** opens with one sentence for the whole fleet ("5 servers: 2 critical, 1 warning,
   1 offline, 1 waiting for an agent") and the servers grouped by application. *shop-web* says
   "2 of 3 up. Minimum 2.", which is the group health rule.
2. **Agents** shows only the agents that need a person, worst first, each with what it
   found in plain sentences. Switch to *All* to see every agent. Search by name, host or address.
3. Open **web-1** in Agents to see what it watches (services, processes, log sources, sensitive files)
   with the current state of each, and how many of its promised reports arrived.

![Agents](screenshots/08-agents.png)

## 2. An alert pins an incident

1. **Alerts:** *payments-db /: Disk 91% (> 85%)*. Open its **Incident**.
2. The incident kept the server as it was at that moment:
   - the load on each component
   - the heaviest processes
   - disks, services
   - who was logged in
   - the log lines around it

   It stays pinned after the data ages out, and even if the server is deleted.
3. Try **Delete**: it is not offered until someone reviews it. The database refuses as well.
4. Write what happened and **Mark as reviewed**. Now an admin can delete it.

![Incident](screenshots/07-incident.png)

## 3. Someone is trying to get in

1. **Security** for the fleet: failed logins by source address, who is logged in now, and the
   event feed.
2. **web-1 → Security**: the brute force from `203.0.113.7` and the changed
   `authorized_keys`. Both raised critical alerts.
3. **web-2 → Security**: port 4444 opened by `nc`, which was not there in the first report (the baseline).

## 4. Fix a failed service from the dashboard

1. About a minute after start, **web-2** shows *shop-api.service: service is down*, with a
   **Restart shop-api.service** button on the alert.
2. Press it. The dashboard asks first, and says it will be recorded under your name. Confirm.
3. The demo agent takes the action on its next report and answers like the real agent
   (`systemctl restart`, then `is-active`). The alert resolves itself.
4. **web-2 → Recovery** shows the history with the output.
5. **Audit log → Recovery** shows who asked, the agent taking it, and the result.

On a real server the agent stays unprivileged. A polkit rule allows exactly `restart` on
exactly the allowed units ([ADR-0008](adr/0008-recovery-at-most-once-polkit.md)). On AWS:
stop nginx on a web server and restart it the same way ([infra/aws/README.md](../infra/aws/README.md)).

![Recovery confirmation](screenshots/10-recovery-confirm.png)

## 5. Roles

1. **Users**: add *viewer@example.com* as a viewer.
2. Sign in as the viewer in a private window. It can see everything except Users and the
   Audit log, and has no buttons that change anything.
3. A viewer that sends a change straight to the API (skipping the dashboard) gets `403`. The
   check is on the server.

## 6. A server goes quiet

1. **web-3** stopped reporting. It is grey on the Fleet page with "Last report 20 min ago.
   Values below are from then", raised *agent stopped reporting*, and leads the
   *Not reporting* view on the Agents page.
2. On your own computer, close the agent window that `start-sentinelops.bat` opened. Within
   a couple of minutes your computer turns offline in the same way. Run the file again and
   it comes back, and the alert resolves itself.

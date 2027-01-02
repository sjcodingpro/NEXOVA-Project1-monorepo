# Server hardening: Nexova

**Status: scripted and rehearsed on a throwaway Ubuntu 24.04 container. Not yet applied to a real server.**
The rehearsal's full output is in [evidence/server-rehearsal.txt](./evidence/server-rehearsal.txt).

## Access

| Who | How they get in | What they can do |
|---|---|---|
| `root` | Never over SSH (`PermitRootLogin no`) | Only through `sudo` |
| `nexova-ops` | SSH with a key; passwords are refused | Daily work. `sudo` asks for a password |
| `nexova-app` (uid 10001) | No login shell | The containers run with this id |

`nexova-ops` is not in the `docker` group, because that group is equivalent to root without a password.

## Folders (`/srv/nexova`)

| Folder | Owner | Mode | The application can |
|---|---|---|---|
| Code | `nexova-ops:nexova-app` | files 640, folders 750 | read |
| `var/state` (accounts) | `nexova-app` | 700 | read and write |
| `var/log` (agent traces, guardrails, memory audit) | `nexova-app` | 750 | read and write |
| `data/raw/rfp` (uploaded RFPs) | `nexova-app` | 750 | read and write |
| `.env` (secrets) | `root` | 600 | not read the file: Docker passes each service its variables |

## Ports

| Port | Service | From the internet |
|---|---|---|
| 22 | SSH | Open, rate limited. `--ssh-from <ip>` restricts it to one address |
| 80, 443 | Caddy: redirect and TLS. Also carries the API's SSE and WebSocket | Open |
| 3000, 3001, 8000 | Website, backoffice, API | Closed: only through Caddy |
| 6379, 6333 | Redis, Qdrant | Closed: internal Docker network, with a password or key |
| 5555 | Flower | Not deployed |
| 8010 | MCP server | Closed: listens on 127.0.0.1 |

**Docker goes around ufw.** A port published with `ports:` is open even if the firewall denies it. So
`docker-compose.prod.yml` publishes only 80 and 443, and the development file publishes on `127.0.0.1`.

## Apply it

Needs an Ubuntu or Debian server with Docker, and a DNS record for the domain, `app.` and `api.`.

```bash
# As root, the last time. Keep this session open until the end.
git clone <repo> /srv/nexova && cd /srv/nexova
cp .env.example .env        # fill it in, with the "Production only" section
./infra/server/harden.sh --user nexova-ops --key-file /root/.ssh/authorized_keys

# In ANOTHER terminal, before closing the first one
ssh nexova-ops@<server>
cd /srv/nexova && sudo docker compose -f docker-compose.prod.yml up -d --build
sudo ./infra/server/verify.sh
```

After the first account registers, make it an administrator:

```bash
sudo docker compose -f docker-compose.prod.yml exec backend .venv/bin/python -m app.users.make_admin <email>
```

## Check it from outside

```bash
ssh root@<server>           # Permission denied (publickey)
nmap -Pn -p- <server>       # only 22, 80 and 443 open
```

## Rehearse it without a server

`./infra/server/rehearse.sh` builds a default Ubuntu with root login and ten open ports, attacks it from a second
container, runs `harden.sh`, and attacks it again.

| | Before | After |
|---|---|---|
| `ssh root@server` | `uid=0(root)` | `Permission denied (publickey)` |
| `ssh nexova-ops@server` | Permission denied | `uid=1001(nexova-ops)` |
| 22, 80, 443 | open | open |
| 3000, 3001, 5555, 6333, 6379, 8000, 8010 | open | filtered |

## Known gaps

- The MCP server has no container, so `docker-compose.prod.yml` doesn't start it. Until it does, the support agent
  answers ticket questions in production with its "couldn't check the ticket" fallback.
- `docker-compose.prod.yml` has been validated with `docker compose config`, but not deployed: it needs a real domain.
  Its interface image was built and answers on its own, running as `node`.

# Demo instance on one VM

One VM runs the whole munshi.ai stack plus munshi's own CPU transcription unit (Whisper `small`,
int8), reachable by HTTPS on a demo domain or through an SSH tunnel, with 2FA. Meeting audio and
transcripts stay on the VM: speech goes only to the unit on the stack network. Minutes and agent
features run only on an LLM route the CTO has confirmed as AND AI-hosted, or are off.

It is a demo, not a production launch. Not covered: backups and restore, an egress capture,
monitoring receivers, more than one user, real (non-test) meetings, Zoom, a GPU or the `turbo`
model, and Hindi/Hinglish accuracy beyond an impression (`small` is knowingly weaker than `turbo`).

Everything below is `make -C andai … PILOT=1`, which adds
`andai/deploy/compose/docker-compose.pilot.yml` to the stack:

| Piece | What it does |
|---|---|
| `edge` (profile `edge`) | nginx on 443 (TLS 1.2/1.3, HSTS one year, no subdomains) and 80 (redirect to `https://<demo-domain>`), proxying to the portal without buffering (the live transcript is a server-sent event stream). Requests for any Host other than `ANDAI_PILOT_DOMAIN` get 421. Config: `andai/deploy/pilot/nginx/munshi.conf.template`. The only non-loopback listener, and only in HTTPS mode. |
| `transcription-api` | nginx with `deploy/transcription/nginx.conf`, on the stack network, no host port. |
| `transcription-worker-1` | `munshi-transcription-cpu` (catalogue image): `MODEL_SIZE=${ANDAI_PILOT_STT_MODEL:-small}`, `DEVICE=cpu`, `COMPUTE_TYPE=int8`, `CPU_THREADS=${ANDAI_PILOT_STT_THREADS:-4}`, `API_TOKEN=${TRANSCRIPTION_SERVICE_TOKEN}`, `HF_HUB_OFFLINE=${ANDAI_PILOT_STT_OFFLINE:-1}`, `mem_limit: 2g`. Weights in the named volume `transcription-models` at `/app/models` (the worker's download root; `model.bin` sits under `models--Systran--faster-whisper-small/snapshots/<revision>/`). |
| STT readers | meeting-api (and through it every bot) and the terminal get `TRANSCRIPTION_SERVICE_URL=http://transcription-api`, whatever the env file says. |
| 16 GB defaults | `RUNTIME_MAX_ACTIVE_BOTS=${ANDAI_PILOT_MAX_ACTIVE_BOTS:-1}`, `ANDAI_ORG_MAX_CONCURRENT_BOTS=${ANDAI_PILOT_ORG_MAX_BOTS:-1}`, `DOCKER_SHM_SIZE=${ANDAI_PILOT_BOT_SHM_SIZE:-2g}` (Chromium's `/dev/shm`). The runtime's docker backend sets no memory limit on a bot container (`RUNTIME_BOT_MEMORY_MB` is k8s-only), so the one-bot cap is what bounds bot memory. |

Without `PILOT=1` none of this is rendered and the stack is exactly the default one.

## 1. The VM

- Azure `Standard_F8s_v2` (8 vCPU, 16 GB) or similar, Ubuntu 24.04 LTS, a 128 GiB Premium SSD data
  disk for Docker's data root. Disk encryption is optional for a demo; `make up` then prints the
  encryption-at-rest warning, which is expected (`andai/docs/encryption-at-rest.md`).
- NSG: 22 from the operator's address only; 443 and 80 from anywhere in HTTPS mode only. Tunnel mode
  opens nothing but 22.
- Software (inside the approved download window): `ca-certificates curl gnupg git make jq`, Docker
  Engine with the Compose and Buildx plugins from Docker's apt repository, `uv` 0.9.22, the repo at a
  merged `development` commit. `make up` builds the catalogue images from the repo and pulls the
  allowlisted third-party images (`andai/images.json`), so it is part of the window too.

The commands below use `/opt/munshi/demo.env` (0600, owned by the user who runs `make`) and the
compose project `munshi-demo`. For one-off commands, `DCV` stands for the Makefile's stack command:

```bash
cd ~/munshi-ai
DCV="env ANDAI_ROOT=$PWD docker compose -p munshi-demo --project-directory deploy/compose \
  -f deploy/compose/docker-compose.yml -f andai/deploy/compose/docker-compose.andai.yml \
  -f andai/deploy/compose/docker-compose.pilot.yml --env-file /opt/munshi/demo.env"
```

## 2. Access modes

| | HTTPS (recommended) | SSH tunnel |
|---|---|---|
| `COMPOSE_PROFILES` | `edge` | empty |
| `ANDAI_ENV` | `production` | `production` |
| `ANDAI_PORTAL_ORIGIN` | `https://<demo-domain>` | `http://127.0.0.1:13100` |
| `ANDAI_PILOT_DOMAIN` | `<demo-domain>` | unused |
| `ANDAI_PILOT_TLS_CERT_FILE` / `ANDAI_PILOT_TLS_KEY_FILE` | host paths of the PEM chain and key (default `/etc/munshi/tls/fullchain.pem`, `privkey.pem`); a missing file stops the edge | unused |
| Reaching the portal | `https://<demo-domain>` | `ssh -L 13100:127.0.0.1:13100 <demo-host>`, then `http://127.0.0.1:13100` |
| Privacy link in meeting chat | `https://<demo-domain>/privacy` works for participants | `${ANDAI_PORTAL_ORIGIN}/privacy` does not resolve for participants: set `ANDAI_PRIVACY_NOTICE_URL` to a public AND AI page, or record the gap |

Cookies: any `ANDAI_ENV` other than `dev` makes the session cookie `Secure`. Browsers keep `Secure`
cookies on `https://` and on `http://127.0.0.1` (a potentially trustworthy origin), so both modes work
with `production`. If sign-in over the tunnel does not keep the session after a reload, set
`ANDAI_ENV=dev` (cookie not `Secure`; acceptable only over the SSH tunnel) and record it. Never use
`dev` with HTTPS, and keep `ANDAI_PORTAL_ORIGIN` equal to the address the browser uses (it is the
only Origin andai-core accepts on state-changing requests and the base of mailed links).

Do not leave `dashboard` (the template's default) or `monitoring` in `COMPOSE_PROFILES`: they are not
part of the demo and cost memory.

## 3. Mail without a relay

With no SMTP relay, keep `SMTP_HOST=mailpit` (the template's default): the bootstrap invite lands in
the stack's Mailpit, whose UI listens on `127.0.0.1:8025` only. Open the set-password link through a
tunnel: `ssh -L 8025:127.0.0.1:8025 <demo-host>`, then `http://127.0.0.1:8025`. With a relay, the
operator types `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` and
`SMTP_STARTTLS` into the env file himself.

## 4. Build `/opt/munshi/demo.env`

Start from the checked-out template and change values in place without printing them. `envset KEY`
reads the value from the variable `V` (never from the command line, so it does not show in `ps`):

```bash
sudo install -d -o "$USER" -m 700 /opt/munshi
install -m 600 ~/munshi-ai/.env.example /opt/munshi/demo.env
envset() {  # envset KEY  (value in $V; replaces KEY= or #KEY=, else appends)
  python3 -I - "$1" /opt/munshi/demo.env <<'PY'
import os, re, sys
key, path = sys.argv[1], sys.argv[2]
line, text, done = f"{key}={os.environ['V']}", open(path).read().splitlines(), False
out = []
for l in text:
    if not done and re.match(rf"^#?{re.escape(key)}=", l):
        out.append(line); done = True
    else:
        out.append(l)
if not done:
    out.append(line)
open(path, "w").write("\n".join(out) + "\n")
PY
}
```

STT (always):

```bash
V=http://transcription-api envset TRANSCRIPTION_SERVICE_URL
V=small envset TRANSCRIPTION_MODEL
V="$(openssl rand -hex 32)" envset TRANSCRIPTION_SERVICE_TOKEN   # generated here, never printed
```

`TRANSCRIPTION_SERVICE_TOKEN` is what meeting-api, the bots and the terminal send, and the overlay
passes the same variable to the unit as `API_TOKEN`, so they always match (`gen-secrets.sh` does not
mint it; compose refuses to start the unit with it empty). The unit ignores `TRANSCRIPTION_MODEL`;
it is set to `small` so the route preflight sees the same model the unit runs.

LLM and agent routes, per the CTO's confirmation:

- **Confirmed AND AI-hosted OLLM routes:** the CTO types the OLLM base URL, key and model ids into
  `ANDAI_LLM_*` (minutes), `MUNSHI_LLM_*` (base URL + `/v1`), `ANDAI_AGENT_*` and
  `MUNSHI_MODEL_ALLOWLIST` himself.
- **Off** (`Confirmed LLM routes: none (minutes and agent off)`):

  ```bash
  for k in ANDAI_LLM_BASE_URL ANDAI_LLM_API_KEY ANDAI_LLM_MODEL MUNSHI_LLM_BASE_URL MUNSHI_LLM_API_KEY \
           MUNSHI_LLM_MODEL MUNSHI_MODEL_ALLOWLIST; do V= envset "$k"; done
  V=http://agent-off.invalid envset ANDAI_AGENT_BASE_URL
  V=off envset ANDAI_AGENT_AUTH_TOKEN
  V=off envset ANDAI_AGENT_MODEL
  ```

  An empty `ANDAI_LLM_BASE_URL` turns minutes off (meetings end with a transcript and no minutes).
  The agent keys cannot be empty: the andai overlay refuses to render without them, because an empty
  `ANTHROPIC_BASE_URL` would send the claude CLI to its vendor's public API. A host under `.invalid`
  never resolves (RFC 6761), so agent and chat features fail with an error and nothing leaves the
  VM. Keep `MUNSHI_LLM_PROVIDER=openai-compat` (its empty base URL falls back to the agent's
  `.invalid` host; the `anthropic` provider would fall back to a public host).

Access mode values from section 2 (`COMPOSE_PROFILES`, `ANDAI_ENV`, `ANDAI_PORTAL_ORIGIN`, and in HTTPS
mode `ANDAI_PILOT_DOMAIN`, `ANDAI_PILOT_TLS_CERT_FILE`, `ANDAI_PILOT_TLS_KEY_FILE`; in tunnel mode
`ANDAI_PRIVACY_NOTICE_URL` if a public page exists). The remaining stack secrets (`ADMIN_TOKEN`,
`INTERNAL_API_SECRET`, `ANDAI_KEK`, the database passwords, …) are filled by `gen-secrets.sh`, which
`make up` runs.

Checks that print counts only:

```bash
grep -v '^[[:space:]]*#' /opt/munshi/demo.env | grep -c __OLLM_          # 0 (make up refuses any)
grep -cE '^(TRANSCRIPTION_SERVICE_URL=http://transcription-api|TRANSCRIPTION_MODEL=small|TRANSCRIPTION_SERVICE_TOKEN=[0-9a-f]{64})$' /opt/munshi/demo.env   # 3
```

## 5. Bring-up and seeding the weights (the download window)

The weights (`Systran/faster-whisper-small`, MIT, about 0.5 GB; faster-whisper 1.2.1's model table)
are downloaded once into `transcription-models`; after that the unit runs offline.

```bash
cd ~/munshi-ai
V=0 envset ANDAI_PILOT_STT_OFFLINE                       # this start only
make -C andai up PROJECT=munshi-demo ENV_FILE=/opt/munshi/demo.env PILOT=1
make -C andai health PROJECT=munshi-demo ENV_FILE=/opt/munshi/demo.env PILOT=1
$DCV exec -T transcription-worker-1 curl -fsS http://localhost:8000/health | jq -e '.status == "healthy" and .model == "small"'
$DCV exec -T transcription-worker-1 sh -c 'sha256sum $(find /app/models -name model.bin)'      # record the hash
$DCV exec -T transcription-worker-1 sh -c 'ls /app/models/models--Systran--faster-whisper-small/snapshots'   # the revision
V=1 envset ANDAI_PILOT_STT_OFFLINE                       # back to offline
$DCV up -d --no-build transcription-worker-1             # recreate only the worker (Compose restarts transcription-api with it)
$DCV exec -T transcription-worker-1 printenv HF_HUB_OFFLINE                                    # 1
$DCV exec -T transcription-worker-1 curl -fsS http://localhost:8000/health | jq -e '.model == "small"'
$DCV exec -T transcription-api wget -qO- http://127.0.0.1/health | jq -e '.model == "small"'  # through the balancer
```

`make up` runs `gen-secrets.sh`, builds the missing catalogue images (or pulls them with `PULL=1`),
starts the stack and waits for it to be healthy (the worker's first start may take a few minutes
while it downloads), then creates and migrates andai-core's database. Pass `PILOT=1` (and the same
`PROJECT` and `ENV_FILE`) on every later `make -C andai` command too.

Then, after the window, with offline mode on:

1. `make -C andai bootstrap PROJECT=munshi-demo ENV_FILE=/opt/munshi/demo.env PILOT=1 EMAIL=<owner> ORG=<org>`
   before anything else that creates users (`canary-setup` included): bootstrap is refused once any
   user exists. It mails the owner a set-password link (Mailpit, section 3).
2. `free -m` for the idle memory figure.
3. The route preflight (section 6).
4. The synthetic STT smoke (section 7).
5. The owner sets his password, signs in, enrols TOTP under Profile → Security and turns on
   "Require two-factor" under Admin → Security.

## 6. Route preflight (before every meeting)

The confirmed lines live in the operator's evidence file, for example:

```text
Confirmed route: model=small; host=local:transcription-api
Confirmed LLM routes: none (minutes and agent off)
```

or, for confirmed OLLM routes, `Confirmed LLM routes: llm=<model>@ollm:<hash8>; agent=<model>@ollm:<hash8>`.

```bash
make -s -C andai route-preflight PROJECT=munshi-demo ENV_FILE=/opt/munshi/demo.env PILOT=1 EXPECT=/tmp/munshi-expect.txt
```

It renders the stack exactly as `up` does and runs `andai/scripts/route_preflight.py` (standard
library only, `python3 -I`: no uv sync, no network). It prints one line per route,
`key model host-class ok|MISMATCH|UNCONFIRMED`, never a URL or a token, and exits 0 only when every
line is `ok`. Host classes: `local:<service>` (a service of the stack), `ollm:<hash8>` (any other host,
named by the first 8 hex of sha256 of its base URL without a trailing `/` or `/v1`, the live
harness's rule), `empty`, `off` (a `.invalid` host) and `unknown` (not a URL). Rows:

| Row | Source | Passes when |
|---|---|---|
| `stt@meeting-api`, `stt@terminal` | `TRANSCRIPTION_SERVICE_URL`, `TRANSCRIPTION_MODEL` | host `local:transcription-api` and model `small`; a public STT host never passes |
| `stt-unit@transcription-worker-1` | the unit's `MODEL_SIZE` | model `small` |
| `llm@andai-core`, `llm@andai-worker` | `ANDAI_LLM_BASE_URL`, `ANDAI_LLM_MODEL` | equals `llm=<model>@ollm:<hash8>`; with `none`, `empty` or `off` |
| `agent@runtime`, `agent@agent-api` | `ANTHROPIC_BASE_URL`, `ANTHROPIC_MODEL` and its three defaults (from `ANDAI_AGENT_*`) | equals `agent=<model>@ollm:<hash8>`; with `none`, `off` (empty means the vendor's public API, so it fails) |
| `completion@runtime`, `completion@agent-api` | `MUNSHI_LLM_BASE_URL` (or the provider's fallback host), `MUNSHI_LLM_MODEL` | equals either confirmed pair, or `empty`/`off` |

To learn the `ollm:<hash8>` of the routes the CTO is confirming, run the preflight once with only the
`Confirmed route:` line: the LLM rows print their host class with status `UNCONFIRMED`. Re-run the
preflight after any upgrade or env change.

## 7. Synthetic STT smoke (an early signal, not a pass criterion)

Inside the worker image, generate 3 s of 16 kHz mono non-speech audio and send 20 requests, two at a
time, timing each (no real speech; the token is read inside the container and never printed):

```bash
$DCV exec -T transcription-worker-1 sh -c 'ffmpeg -loglevel error -y -f lavfi -i "sine=frequency=440:duration=3" -f lavfi -i "anoisesrc=d=3:a=0.05" -filter_complex amix -ar 16000 -ac 1 /tmp/smoke.wav'
$DCV exec -T transcription-worker-1 sh -c '   # $API_TOKEN is the unit token, already in its env
  for i in $(seq 1 10); do
    for j in 1 2; do curl -s -o /dev/null -w "%{time_total} %{http_code}\n" -H "X-API-Key: $API_TOKEN" \
      -F file=@/tmp/smoke.wav -F model=small http://transcription-api/v1/audio/transcriptions & done; wait
  done'
```

Compute the p95 of `time_total` and the count of `503`. The unit's VAD drops non-speech, so repeat
against a one-off worker without it, on the same weights and offline:
`$DCV run -d --no-deps --name munshi-stt-smoke -e VAD_FILTER=false -e HF_HUB_OFFLINE=1 transcription-worker-1`,
send the same requests to `http://munshi-stt-smoke:8000/v1/audio/transcriptions`, then
`docker rm -f munshi-stt-smoke`. A p95 over 4 s or any 503 goes to the CTO before any demo meeting.

## 8. During the demo

- No upgrade, image rebuild or container recreate while a meeting runs.
- Before each meeting: the route preflight passes.
- Watch memory with `free -m` and `docker stats --no-stream`. Escalate (do not relax a bound) if a
  container is OOM-killed, available memory falls under 1.5 GiB, the last line lags more than 10 s,
  or the worker answers 503: the options are trimming services, a 32 GB size, or a GPU VM with the
  `turbo` model.
- Stop with `make -C andai down PROJECT=munshi-demo ENV_FILE=/opt/munshi/demo.env PILOT=1` (volumes
  are kept).

## Troubleshooting

| Symptom | Cause |
|---|---|
| Every HTTPS request answers 421 | `ANDAI_PILOT_DOMAIN` is not the domain in the browser |
| `edge` does not start | a TLS file named by `ANDAI_PILOT_TLS_CERT_FILE` / `_KEY_FILE` is missing (it is never created) |
| `transcription-worker-1` unhealthy right after start, offline | the `transcription-models` volume has no weights: seed it (section 5) |
| Bots join but no transcript; meeting-api logs a transcription 401 | the unit was started before `TRANSCRIPTION_SERVICE_TOKEN` changed: recreate the worker and meeting-api |
| STT answers 502 after the worker was replaced outside Compose | `transcription-api` (nginx) still holds the old worker address: `$DCV restart transcription-api` |
| Sign-in does not survive a reload over the tunnel | see Cookies in section 2 |
| `make up` refuses the env file | an `__OLLM_` placeholder is left (section 4) |

Known limit: the portal believes no proxy in front of it (`ANDAI_PORTAL_TRUSTED_PROXIES` is unset), so
behind the edge every request carries the edge's address; the login limiter then counts attempts per
email from that one address. Acceptable for a one-user demo.

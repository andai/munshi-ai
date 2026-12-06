# andai/Makefile — one-command bring-up of Munshi + the andai overlay (PLAT-01), and the image
# catalogue every service runs (PLAT-06).
#
#   make -C andai up            # the single documented bring-up command
#   make -C andai health        # every service healthy?
#   make -C andai db-init       # create andai-core's database and roles (idempotent; `up` runs it)
#   make -C andai db-migrate    # migrate andai-core's database to head (`up` runs it)
#   make -C andai bootstrap EMAIL=owner@example.com ORG="Example Ltd"   # first org + owner, once
#   make -C andai principals-sync  # re-apply every org principal's platform settings (idempotent)
#   make -C andai canary-setup     # create the canary org andai-worker sends canary bots as (once)
#   make -C andai kek-status | kek-rewrap [DRY_RUN=1] [BATCH=100]   # key rotation (runbooks/key-rotation.md)
#   make -C andai encryption-check PROJECT=andai-e2e   # are the project's data volumes on encrypted disks?
#   make -C andai erase-user PROJECT=… EMAIL=… CONFIRM=… [AUDIT_ORG=id] | erase-status PROJECT=… ID=…   # docs/erasure.md
#   make -C andai live-dispatch URL='<test meeting link>' LANGUAGE_CODE=en   # live harness (docs/live-test.md)
#   make -C andai load-test PROJECT=andai-e2e N=8 CAP=5 HOLD_S=180 EMAIL=… PASSWORD_FILE=…   # docs/load-test.md
#   make -C andai images        # build every image in andai/images.json from this repo
#   make -C andai images-check  # the stack references only catalogue images (+ the allowlist)
#   make -C andai env-check     # the root .env.example lists every variable a container reads
#   make -C andai env-example   # regenerate the `# used by:` lines in the root .env.example
#   make -C andai monitoring-check   # promtool, amtool and percli over the monitoring configs (pinned images)
#   make -C andai up PROJECT=munshi-demo ENV_FILE=/opt/munshi/demo.env PILOT=1   # demo/pilot host (docs/demo-instance.md)
#   make -C andai route-preflight PILOT=1 EXPECT=/abs/confirmed.txt   # every model route is the confirmed one
#   make -C andai images-push   # push every catalogue image at VERSION to ghcr.io/andai
#
# `make -C andai` runs with cwd=andai/, so every path below is absolute, derived from ROOT.
# Munshi's compose file keeps its own relative paths because --project-directory is deploy/compose.
# Override the env file with ENV_FILE=/abs/path (default: <repo>/.env, git-ignored; template: <repo>/.env.example)
# and the compose project with PROJECT=name (default: andai-meet).
# PILOT=1 adds the demo/pilot overlay (TLS edge under profile `edge`, the CPU transcription unit,
# 16 GB defaults; andai/deploy/compose/docker-compose.pilot.yml) to every stack command; without it
# the stack renders exactly as before. env-check, env-example and images-check always read it too.

ROOT := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))/..)
ENV_FILE ?= $(ROOT)/.env
PROJECT ?= andai-meet
# Images: ghcr.io/andai/munshi-<name>:$(VERSION) for every entry of andai/images.json, built
# for PLATFORM (the dev VM is linux/amd64; Apple silicon builds it emulated). PULL=1 makes `up` pull
# the published images instead of building missing ones. ONLY=a,b limits `images` to those entries.
VERSION := $(shell cat $(ROOT)/VERSION)
PLATFORM ?= linux/amd64
PULL ?=
ONLY ?=
IMAGES = python3 -I $(ROOT)/andai/scripts/images.py
# images-check renders the tracked template (no secrets), not the operator's .env.
CHECK_ENV_FILE ?= $(ROOT)/.env.example
# Shell variables override --env-file in Compose interpolation, and Munshi's compose file interpolates
# ANTHROPIC_* / CLAUDE_CODE_OAUTH_TOKEN / HOST_CLAUDE_CREDENTIALS (incl. a credentials bind mount).
# Strip them so a developer shell (e.g. one running Claude Code) can never inject an Anthropic
# endpoint or credential (D-22). The OLLM agent values come only from ANDAI_AGENT_* in ENV_FILE.
STRIP_ENV := -u ANTHROPIC_API_KEY -u ANTHROPIC_AUTH_TOKEN -u ANTHROPIC_BASE_URL -u ANTHROPIC_MODEL -u ANTHROPIC_DEFAULT_OPUS_MODEL -u ANTHROPIC_DEFAULT_SONNET_MODEL -u ANTHROPIC_DEFAULT_HAIKU_MODEL -u CLAUDE_CODE_OAUTH_TOKEN -u HOST_CLAUDE_CREDENTIALS
PILOT ?=
PILOT_FILE := $(ROOT)/andai/deploy/compose/docker-compose.pilot.yml
DC = env $(STRIP_ENV) ANDAI_ROOT=$(ROOT) docker compose -p $(PROJECT) --project-directory $(ROOT)/deploy/compose -f $(ROOT)/deploy/compose/docker-compose.yml -f $(ROOT)/andai/deploy/compose/docker-compose.andai.yml $(if $(filter 1,$(PILOT)),-f $(PILOT_FILE)) --env-file $(ENV_FILE)
# Image variables a shell could export over the env file; images-check must see the template's values.
STRIP_IMAGE_ENV := -u IMAGE_TAG -u BROWSER_IMAGE -u AGENT_IMAGE -u AGENT_WORKER_IMAGE -u DASHBOARD_IMAGE -u COMPOSE_PROFILES
WAIT_TIMEOUT ?= 600
S ?=
# andai-core's database bootstrap (run by psql inside the postgres container).
DB_INIT_SQL := $(ROOT)/andai/services/core/migrations/db-init.sql
# $(call env_value,KEY): shell pipeline printing KEY's last value in ENV_FILE, unquoted. Secrets are
# read into shell variables and passed to containers through the environment, never as arguments.
env_value = grep -E '^$(1)=' "$(ENV_FILE)" | tail -n 1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$$//'

.PHONY: help config config-json config-services up db-init db-migrate bootstrap principals-sync canary-setup kek-status kek-rewrap erase-user erase-status encryption-check live-dispatch load-test route-preflight agent-worker images images-check images-push env-check env-example monitoring-check down ps logs health _env-ready _env-file _env-stack-json

help:
	@echo "make -C andai up       gen secrets, build missing catalogue images (PULL=1: pull them), start, wait healthy, db-init, db-migrate"
	@echo "make -C andai db-init | db-migrate                       andai database + roles (idempotent) | migrate to head"
	@echo "make -C andai bootstrap EMAIL=a@b.c ORG=name [NAME=..]   first org + owner (mails a set-password link)"
	@echo "make -C andai principals-sync                            re-apply org principals' platform settings (prefix, tapes off, cap)"
	@echo "make -C andai canary-setup                               create the canary org + principal andai-worker uses (once)"
	@echo "make -C andai kek-status | kek-rewrap [DRY_RUN=1] [BATCH=n]   sealed values per KEK | move them onto the active KEK"
	@echo "make -C andai encryption-check PROJECT=name              do the project's Postgres + object-storage volumes sit on encrypted storage?"
	@echo "make -C andai erase-user PROJECT=name EMAIL=e CONFIRM=e [AUDIT_ORG=id] | erase-status PROJECT=name ID=id   erase a person across orgs | a request's state"
	@echo "make -C andai live-dispatch URL=link [LANGUAGE_CODE=en] [STOP_AFTER=s] [LOG=/abs/file] [PRIVACY_URL=url]   real bot into a TEST meeting (PRIVACY_URL: + chat notice)"
	@echo "make -C andai load-test PROJECT=name N=n CAP=c HOLD_S=s EMAIL=e PASSWORD_FILE=/abs [THRESHOLD=0.95] [REPORT=/abs/out.json]   mock-bot load test on a TEST stack"
	@echo "make -C andai images [ONLY=a,b] [PLATFORM=linux/amd64]   build the catalogue (andai/images.json)"
	@echo "make -C andai images-check | images-push                 stack uses only catalogue images | publish"
	@echo "make -C andai env-check | env-example                    root .env.example is complete | regenerate its used-by lines"
	@echo "make -C andai monitoring-check                           promtool check/test, amtool on two renders, Perses lint (pinned images)"
	@echo "make -C andai route-preflight EXPECT=/abs/file [PILOT=1]  every STT/LLM/agent route matches the 'Confirmed …' lines (no values printed)"
	@echo "PILOT=1 on any stack command adds the demo/pilot overlay (andai/docs/demo-instance.md)"
	@echo "make -C andai health   HTTP health on 127.0.0.1 + container states"
	@echo "make -C andai ps | logs [S=service] | down | config"
	@echo "ENV_FILE=$(ENV_FILE)  PROJECT=$(PROJECT)"

## config — validate the merged compose config (quiet: the merged config contains secrets).
config:
	@test -f "$(ENV_FILE)" || { echo "missing $(ENV_FILE)" >&2; exit 1; }
	$(DC) config --quiet

## config-json / config-services — the merged config exactly as `up` renders it (shell-stripped).
config-json:
	@$(DC) config --format json

config-services:
	@$(DC) config --services

## _env-file — the env file exists.
_env-file:
	@test -f "$(ENV_FILE)" || { echo "missing $(ENV_FILE)" >&2; exit 1; }

## _env-ready — the env file exists, is not the tracked template, and has no OLLM placeholders.
_env-ready:
	@test -f "$(ENV_FILE)" || { echo "missing $(ENV_FILE): cp .env.example .env (repo root) and fill the __OLLM_*__ values" >&2; exit 1; }
	@case "$(ENV_FILE)" in *.example) echo "ENV_FILE must not be the tracked template" >&2; exit 1;; esac
	@if grep -v '^[[:space:]]*#' "$(ENV_FILE)" | grep -q '__OLLM_'; then echo "$(ENV_FILE) still has __OLLM_*__ placeholders; fill them first (andai/docs/dev-vm.md)" >&2; exit 1; fi

## up — the single bring-up command. Every Munshi, bot, agent-worker and andai image is a catalogue
## image built from this repo (andai/images.json). Images the stack needs that are not on this machine
## are built (`images`), or pulled from ghcr.io/andai with PULL=1; nothing else is pulled
## except the allowlisted third-party images (postgres, valkey, versitygw). --no-build at start time.
## Once the stack is healthy, andai-core's database is created (db-init) and migrated (db-migrate).
## Last, the encryption-at-rest verdict of the data volumes is printed as a warning; it never fails
## the bring-up.
up: _env-ready
	$(ROOT)/andai/scripts/gen-secrets.sh "$(ENV_FILE)"
	$(DC) config --format json | $(IMAGES) ensure --version $(VERSION) --platform $(PLATFORM) $(if $(filter 1,$(PULL)),--pull)
	$(DC) up -d --no-build --wait --wait-timeout $(WAIT_TIMEOUT)
	$(MAKE) --no-print-directory db-init db-migrate
	@$(ROOT)/andai/scripts/encryption_check.sh "$(PROJECT)" || echo "warning: the data volumes of $(PROJECT) are not proved encrypted at rest; see andai/docs/encryption-at-rest.md" >&2

## db-init — create the `andai` database and the roles andai_owner / andai_app / andai_scan on the running
## postgres service by piping migrations/db-init.sql into psql inside the container (superuser over
## the local socket). Idempotent, and works on an existing volume (no init-script mount). Re-running
## re-applies the passwords from ENV_FILE.
db-init: _env-file
	@set -e; \
	 owner="$$($(call env_value,ANDAI_DB_PASSWORD_OWNER))"; app="$$($(call env_value,ANDAI_DB_PASSWORD_APP))"; \
	 if [ -z "$$owner" ] || [ -z "$$app" ]; then \
	   echo "db-init: ANDAI_DB_PASSWORD_OWNER / ANDAI_DB_PASSWORD_APP are empty in $(ENV_FILE); run andai/scripts/gen-secrets.sh" >&2; exit 1; \
	 fi; \
	 ANDAI_DB_PASSWORD_OWNER="$$owner" ANDAI_DB_PASSWORD_APP="$$app" \
	   $(DC) exec -T -e ANDAI_DB_PASSWORD_OWNER -e ANDAI_DB_PASSWORD_APP postgres \
	   sh -c 'exec psql -q -v ON_ERROR_STOP=1 -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" -f -' < "$(DB_INIT_SQL)"; \
	 echo "db-init: database andai and roles andai_owner, andai_app, andai_scan ready"

## db-migrate — run andai-core's Alembic migrations to head as andai_owner, in a one-shot andai-core
## container. The owner URL goes only to that container; the running service never holds it.
db-migrate: _env-file
	@set -e; \
	 owner="$$($(call env_value,ANDAI_DB_PASSWORD_OWNER))"; \
	 if [ -z "$$owner" ]; then echo "db-migrate: ANDAI_DB_PASSWORD_OWNER is empty in $(ENV_FILE)" >&2; exit 1; fi; \
	 ANDAI_DB_URL_OWNER="postgresql+psycopg://andai_owner:$$owner@postgres:5432/andai" \
	   $(DC) run --rm -T -e ANDAI_DB_URL_OWNER andai-core python -m alembic upgrade head

## bootstrap — create the first org and its owner in the running andai-core (refused once any user
## exists). The owner gets a set-password link by mail (the stack's Mailpit unless SMTP_* say otherwise).
EMAIL ?=
ORG ?=
NAME ?=
bootstrap: _env-file
	@test -n "$(EMAIL)" && test -n "$(ORG)" || { echo "usage: make -C andai bootstrap EMAIL=owner@example.com ORG='Example Ltd' [NAME='A. Owner']" >&2; exit 2; }
	$(DC) exec -T andai-core python -m andai_core bootstrap --email "$(EMAIL)" --org "$(ORG)" $(if $(NAME),--name "$(NAME)")

## principals-sync — re-apply every existing org principal's platform settings (storage prefix
## org/<org_id>, diagnostic tapes off, ANDAI_ORG_MAX_CONCURRENT_BOTS) in the running andai-core.
## Idempotent; prints counts only. Needs the andai database at head (db-migrate).
principals-sync: _env-file
	$(DC) exec -T andai-core python -m andai_core principals-sync

## canary-setup — create the canary org (flag is_canary) and its platform principal in the running
## andai-core, once; andai-worker sends every canary bot as this org (andai/docs/runbooks/canaries.md).
## Idempotent. Needs the andai database at head (db-migrate) and the KEK.
canary-setup: _env-file
	$(DC) exec -T andai-core python -m andai_core canary-setup

## kek-status / kek-rewrap — key rotation in the running andai-core (andai/docs/runbooks/key-rotation.md).
## kek-status prints how many sealed values each KEK wraps (exit 1 while any is under a key other
## than the active one); kek-rewrap moves them onto the active KEK (idempotent; DRY_RUN=1 writes
## nothing; BATCH=n rows per transaction). Both print counts and key ids only.
DRY_RUN ?=
BATCH ?=
kek-status: _env-file
	@$(DC) exec -T andai-core python -m andai_core kek-status

kek-rewrap: _env-file
	@$(DC) exec -T andai-core python -m andai_core kek-rewrap $(if $(filter 1,$(DRY_RUN)),--dry-run) $(if $(BATCH),--batch "$(BATCH)")

## erase-user / erase-status — the operator's user erasure across orgs (andai/docs/erasure.md).
## erase-user asks for the erasure of EMAIL (CONFIRM must repeat it) in every org they belong to and
## of their account; it refuses anyone who owns an org. AUDIT_ORG=id names the org whose trail
## records an account-only erasure of a user with no membership left. erase-status ID=id prints a
## request's state, step and counts. Both print ids, states and counts only. PROJECT must be given.
CONFIRM ?=
AUDIT_ORG ?=
ID ?=
erase-user: _env-file
	@test "$(origin PROJECT)" != file || { echo "usage: make -C andai erase-user PROJECT=<compose project> EMAIL=<address> CONFIRM=<address> [AUDIT_ORG=<org id>]" >&2; exit 2; }
	@test -n "$(EMAIL)" && test -n "$(CONFIRM)" || { echo "usage: make -C andai erase-user PROJECT=<compose project> EMAIL=<address> CONFIRM=<address> [AUDIT_ORG=<org id>]" >&2; exit 2; }
	@$(DC) exec -T andai-core python -m andai_core erase-user --email '$(EMAIL)' --confirm '$(CONFIRM)' $(if $(AUDIT_ORG),--audit-org '$(AUDIT_ORG)')

erase-status: _env-file
	@test "$(origin PROJECT)" != file || { echo "usage: make -C andai erase-status PROJECT=<compose project> ID=<request id>" >&2; exit 2; }
	@test -n "$(ID)" || { echo "usage: make -C andai erase-status PROJECT=<compose project> ID=<request id>" >&2; exit 2; }
	@$(DC) exec -T andai-core python -m andai_core erase-status --id '$(ID)'

## encryption-check — read-only: do PROJECT's Postgres and object-storage volumes sit on encrypted
## storage (dm-crypt on Linux; FileVault under Docker Desktop on macOS)? Exit 0 encrypted, 1 NOT,
## 2 unknown. PROJECT must be given (andai/docs/encryption-at-rest.md).
encryption-check:
	@test "$(origin PROJECT)" != file || { echo "usage: make -C andai encryption-check PROJECT=<compose project>" >&2; exit 2; }
	@$(ROOT)/andai/scripts/encryption_check.sh "$(PROJECT)"

## live-dispatch — the live harness (andai/docs/live-test.md, andai/scripts/live_dispatch.py): with
## the operator test principal (tapes off, a key minted for the run and revoked after it), send the
## real bot to URL (a test meeting only) transcribing LANGUAGE_CODE, and print status changes and
## transcript lag as redacted JSON lines until Ctrl-C, STOP_AFTER seconds or the meeting ends.
## LOG=/abs/file also appends the lines there. LANGUAGE_CODE, not LANG (the locale variable). The
## recipe is not echoed, so the meeting link stays off the terminal.
URL ?=
LANGUAGE_CODE ?= en
STOP_AFTER ?=
LOG ?=
live-dispatch: _env-file
	@test -n "$(URL)" || { echo "usage: make -C andai live-dispatch URL='<test meeting link>' [LANGUAGE_CODE=en|hi] [STOP_AFTER=seconds] [LOG=/abs/file] [ENV_FILE=/abs/env] [PRIVACY_URL=https://… (posts the default recording notice in chat)]" >&2; exit 2; }
	@uv run --directory $(ROOT)/andai python scripts/live_dispatch.py --env-file "$(ENV_FILE)" --url '$(URL)' --language "$(LANGUAGE_CODE)" $(if $(STOP_AFTER),--stop-after "$(STOP_AFTER)") $(if $(LOG),--log "$(LOG)") $(if $(PRIVACY_URL),--disclosure --privacy-url '$(PRIVACY_URL)')

## load-test — N concurrent mock meetings through andai-core on a TEST stack (andai/docs/load-test.md,
## andai_core.testing.load). Refuses PROJECT=andai-meet, a runtime whose bot image is not the mock bot
## (the links are random Zoom numbers a real bot would try to join) and a runtime whose
## RUNTIME_MAX_ACTIVE_BOTS is not CAP. Runs principals-sync first so the org cap the driver checks is
## the one the platform applies. EMAIL/PASSWORD_FILE: a member of the load org, 2FA off. The report
## (counts and timings only) goes to stdout and REPORT; exit 0 pass, 1 fail, 2 setup error.
N ?=
CAP ?=
HOLD_S ?=
PASSWORD_FILE ?=
THRESHOLD ?= 0.95
REPORT ?= $(or $(TMPDIR),/tmp)/munshi-load-report.json
load-test: _env-file
	@test "$(origin PROJECT)" != file && test -n "$(N)" && test -n "$(CAP)" && test -n "$(HOLD_S)" && test -n "$(EMAIL)" && test -n "$(PASSWORD_FILE)" || { echo "usage: make -C andai load-test PROJECT=<test project> N=n CAP=c HOLD_S=s EMAIL=member@load-org PASSWORD_FILE=/abs/file [THRESHOLD=0.95] [REPORT=/abs/out.json] [ENV_FILE=/abs/env]" >&2; exit 2; }
	@test "$(PROJECT)" != andai-meet || { echo "load-test: refused on the live stack (PROJECT=andai-meet); use a test project" >&2; exit 2; }
	@set -e; \
	 image="$$($(DC) exec -T runtime printenv BROWSER_IMAGE || true)"; \
	 case "$$image" in *mock-bot*) ;; *) echo "load-test: the runtime's bot image is not the mock bot; refusing (set BROWSER_IMAGE=mock-bot:dev)" >&2; exit 2;; esac; \
	 cap="$$($(DC) exec -T runtime printenv RUNTIME_MAX_ACTIVE_BOTS || true)"; \
	 if [ "$$cap" != "$(CAP)" ]; then echo "load-test: the runtime's RUNTIME_MAX_ACTIVE_BOTS is '$$cap', not CAP=$(CAP)" >&2; exit 2; fi; \
	 $(DC) exec -T andai-core python -m andai_core principals-sync; \
	 org_cap="$$($(DC) exec -T andai-core python -c 'from andai_core.settings import get_settings; print(get_settings().org_max_concurrent_bots)')"; \
	 port="$$($(call env_value,ANDAI_CORE_PORT))"; origin="$$($(call env_value,ANDAI_PORTAL_ORIGIN))"; \
	 uv run --directory $(ROOT)/andai python -m andai_core.testing.load \
	   --base "http://127.0.0.1:$${port:-18300}" --origin "$${origin:-http://127.0.0.1:13100}" \
	   --email "$(EMAIL)" --password-file "$(PASSWORD_FILE)" --org-cap "$$org_cap" \
	   --n "$(N)" --cap "$(CAP)" --hold-s "$(HOLD_S)" --threshold "$(THRESHOLD)" --report "$(REPORT)"

## route-preflight — before every demo or pilot meeting (andai/docs/demo-instance.md): render the
## stack exactly as `up` does and check each STT, minutes-LLM, agent and completion route against the
## `Confirmed route:` / `Confirmed LLM routes:` lines in EXPECT (andai/scripts/route_preflight.py,
## stdlib only, so no uv sync and no network). Prints `key model host-class status` per route and
## never a URL or token; exit 0 only when every route is ok. Pass the same PILOT as `up`.
EXPECT ?=
route-preflight: _env-file
	@test -n "$(EXPECT)" || { echo "usage: make -C andai route-preflight EXPECT=/abs/confirmed.txt [PILOT=1] [PROJECT=…] [ENV_FILE=…]" >&2; exit 2; }
	@$(DC) config --format json | python3 -I $(ROOT)/andai/scripts/route_preflight.py --expect "$(EXPECT)"

## images — build every catalogue entry in order (bases first), tagged
## ghcr.io/andai/munshi-<name>:$(VERSION) and :dev; prints size and build time per image.
images:
	$(IMAGES) build --version $(VERSION) --platform $(PLATFORM) $(if $(ONLY),--only $(ONLY))

## agent-worker — just the hardened andai agent-worker image (D-22), FROM munshi-agent-worker:$(VERSION).
agent-worker:
	$(IMAGES) build --version $(VERSION) --platform $(PLATFORM) --only agent-worker,agent-worker-hardened

## images-check — render the merged compose config from the tracked template (all profiles, the pilot
## overlay included) and the self-hosted STT compose files, and fail on any image that is neither a
## catalogue image at $(VERSION) nor on images.json's third_party allowlist; also checks every catalogue Dockerfile's
## FROM lines. ALLOW_TEST_IMAGES=1 accepts the mock-bot:dev test alias (CI/test override only).
## _env-stack-json — the whole stack (every profile) rendered WITHOUT interpolation from the tracked
## template, so each service's ${VAR} references stay visible: a JSON array of two renders, the
## default stack and the stack with the PILOT=1 overlay. Both are needed because the overlay replaces
## some default environment entries (a key read only without PILOT=1 still counts). No secrets are read.
ENV_STACK = env $(STRIP_ENV) ANDAI_ROOT=$(ROOT) COMPOSE_PROFILES='*' docker compose -p env-check --project-directory $(ROOT)/deploy/compose -f $(ROOT)/deploy/compose/docker-compose.yml -f $(ROOT)/andai/deploy/compose/docker-compose.andai.yml
_env-stack-json:
	@set -e; printf '['; \
	 $(ENV_STACK) --env-file $(CHECK_ENV_FILE) config --no-interpolate --format json; printf ','; \
	 $(ENV_STACK) -f $(PILOT_FILE) --env-file $(CHECK_ENV_FILE) config --no-interpolate --format json; printf ']'

## env-check — the root .env.example lists every variable a container reads (with and without the
## pilot overlay), nothing unused, and its `# used by:` lines are current (gate:env-example; pre-push).
env-check:
	@$(MAKE) --no-print-directory -s _env-stack-json | python3 -I $(ROOT)/andai/scripts/env_example.py --compose-json - --env-example $(CHECK_ENV_FILE) --check

## env-example — regenerate the `# used by:` lines in the root .env.example after adding or moving a key.
env-example:
	@$(MAKE) --no-print-directory -s _env-stack-json | python3 -I $(ROOT)/andai/scripts/env_example.py --compose-json - --env-example $(CHECK_ENV_FILE) --write

## monitoring-check — the monitoring configs against the pinned images (andai/images.json third_party),
## offline (--network none): `promtool check config` and `promtool test rules` (each alert at its
## threshold); `amtool check-config` on two renders of alerting_config.py, every receiver off and
## every receiver on (email to a placeholder address, Slack and Teams URL files pointing at the
## local sink); `percli lint` of the Perses provisioning against the image's own plugin archive.
## Renders run with a cleared environment, so no value of the operator's shell or env file is used.
MON := $(ROOT)/andai/deploy/monitoring
third_party = $(shell python3 -I -c 'import json,sys; print(next(i for i in json.load(open(sys.argv[1]))["third_party"] if i.startswith(sys.argv[2] + ":")))' $(ROOT)/andai/images.json $(1))
RENDER = env -i PATH="$$PATH" HOME="$$HOME" ANDAI_ENV=dev uv run --quiet --directory $(ROOT)/andai python -m andai_worker.alerting_config
monitoring-check:
	@set -e; prom="$(call third_party,prom/prometheus)"; am="$(call third_party,prom/alertmanager)"; perses="$(call third_party,persesdev/perses)"; \
	 t="$$(mktemp -d)"; trap 'rm -rf "$$t"' EXIT; \
	 echo "== promtool check config"; \
	 docker run --rm --network none --entrypoint /bin/promtool -v "$(MON)/prometheus:/etc/prometheus:ro" "$$prom" check config /etc/prometheus/prometheus.yml; \
	 echo "== promtool test rules"; \
	 docker run --rm --network none --entrypoint /bin/promtool -v "$(MON)/prometheus:/etc/prometheus:ro" "$$prom" test rules /etc/prometheus/rules/tests/munshi-alerts.test.yml; \
	 mkdir -p "$$t/off" "$$t/on" "$$t/secrets"; \
	 printf 'http://alert-sink:8000/slack\n' > "$$t/secrets/slack_webhook_url"; \
	 printf 'http://alert-sink:8000/teams\n' > "$$t/secrets/teams_webhook_url"; \
	 $(RENDER) --out "$$t/off/alertmanager.yml" --secrets-dir "$$t/secrets" --templates-dir "$(MON)/alertmanager/templates" --state-file "$$t/off/state.json"; \
	 env -i PATH="$$PATH" HOME="$$HOME" ANDAI_ENV=dev ANDAI_ALERT_EMAIL=ops@example.test ANDAI_ALERT_SLACK=1 ANDAI_ALERT_TEAMS=1 SMTP_USER=alerts SMTP_PASSWORD=placeholder \
	   uv run --quiet --directory $(ROOT)/andai python -m andai_worker.alerting_config --out "$$t/on/alertmanager.yml" --secrets-dir "$$t/secrets" --templates-dir "$(MON)/alertmanager/templates" --state-file "$$t/on/state.json"; \
	 for r in off on; do \
	   echo "== amtool check-config ($$r)"; \
	   docker run --rm --network none --entrypoint /bin/amtool -v "$$t:$$t:ro" -v "$(MON)/alertmanager/templates:$(MON)/alertmanager/templates:ro" "$$am" check-config "$$t/$$r/alertmanager.yml"; \
	 done; \
	 echo "== percli lint"; \
	 for f in project.yaml datasource.yaml dashboards/joins.yaml dashboards/asr.yaml dashboards/gpu.yaml dashboards/pipeline.yaml dashboards/intake.yaml dashboards/email.yaml; do \
	   docker run --rm --network none --user 0:0 --entrypoint /bin/percli -v "$(MON)/perses/provisioning:/provisioning:ro" "$$perses" \
	     lint -f "/provisioning/$$f" --plugin.path /etc/perses/plugins-archive; \
	 done; \
	 echo "monitoring-check: ok"

images-check:
	@set -e; t="$$(mktemp -d)"; trap 'rm -rf "$$t"' EXIT; \
	 env $(STRIP_IMAGE_ENV) $(MAKE) --no-print-directory -s config-json ENV_FILE=$(CHECK_ENV_FILE) COMPOSE_PROFILES='*' PILOT=1 > "$$t/stack.json"; \
	 for f in docker-compose.yml docker-compose.cpu.yml; do \
	   env $(STRIP_IMAGE_ENV) IMAGE_TAG=$(VERSION) docker compose -f $(ROOT)/deploy/transcription/$$f config --format json > "$$t/transcription-$$f.json"; \
	 done; \
	 $(IMAGES) check --version $(VERSION) $(if $(filter 1,$(ALLOW_TEST_IMAGES)),--allow-test-images) "$$t"/*.json

## images-push — push every catalogue image at $(VERSION) (agent-worker-hardened and the andai images
## included; not the :dev or test tags) to ghcr.io/andai. Refuses without a ghcr.io login in
## the docker config, or if any image is missing locally or is not $(PLATFORM). Log in first (the
## token goes straight from gh to docker, never onto the screen):
##   gh auth refresh -h github.com -s write:packages
##   gh auth token | docker login ghcr.io -u "$(gh api user -q .login)" --password-stdin
images-push:
	$(IMAGES) push --version $(VERSION) --platform $(PLATFORM)

down:
	$(DC) down

ps:
	$(DC) ps -a

logs:
	$(DC) logs --tail=200 $(S)

health:
	@$(DC) ps -a --format '{{.Service}}|{{.State}}|{{.Health}}|{{.ExitCode}}' | $(ROOT)/andai/scripts/health.sh "$(ENV_FILE)" -

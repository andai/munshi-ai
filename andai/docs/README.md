# andai/docs

Operator docs: `dev-vm.md` (single-VM bring-up), `demo-instance.md` (a demo on one VM with
`PILOT=1`: TLS edge or SSH tunnel, munshi's own CPU transcription unit, route preflight),
`kubernetes.md` (the Helm chart: Secrets,
install, node pools, bot cap, object storage, monitoring), `live-test.md` (live test meetings
from a Mac with the real bot), `stt-self-hosted.md` (self-hosted speech-to-text for production),
`stt-eval.md` (comparing STT models on consented audio with `andai_core.testing.stt_eval`),
`audit-actions.md` (every audited action, generated from the registry), `encryption-at-rest.md`
(what munshi encrypts, what the operator must, and `make -C andai encryption-check`),
`load-test.md` (concurrent mock meetings and the bot cap, `make -C andai load-test`),
`metrics.md` (every metric the services expose, its labels and what it is for), `erasure.md`
(erasing a person's data: scope, SLA, what stays, backups and other copies) and
`runbooks/` (canaries and alerts, bot hotfix, key rotation, tenant admission).

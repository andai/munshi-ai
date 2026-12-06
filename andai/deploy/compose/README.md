# andai/deploy/compose

`docker-compose.andai.yml` is the overlay on `deploy/compose/docker-compose.yml`: andai services,
model endpoint wiring, loopback-only ports. Its environment template is the repo-root `.env.example`
(copy to `.env` at the repo root, git-ignored), which lists every variable a container reads.

`docker-compose.pilot.yml` is the demo/pilot overlay merged last with `PILOT=1`: a TLS edge under the
`edge` profile, munshi's own CPU transcription unit on the stack network, and 16 GB defaults
(`andai/docs/demo-instance.md`).

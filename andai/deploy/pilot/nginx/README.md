# andai/deploy/pilot/nginx

`munshi.conf.template` is the `edge` service's nginx config (profile `edge`, `PILOT=1`): 80 redirects
to `https://<ANDAI_PILOT_DOMAIN>`, 443 serves the portal for that domain only (TLS 1.2/1.3, HSTS,
unbuffered for the live transcript stream). The nginx image renders it with envsubst at start
(`MUNSHI_EDGE_DOMAIN`). See `andai/docs/demo-instance.md`.

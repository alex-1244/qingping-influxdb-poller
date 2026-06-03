# Design: Private Registry + Portainer Deployment to Raspberry Pi

**Date:** 2026-06-03
**Status:** Approved

## Goal

Deploy the qingping-influxdb-poller stack to a Raspberry Pi 5 (192.168.0.104) running Portainer, using a private Docker registry hosted on the Pi itself:

1. Deploy a private Docker registry as a Portainer stack on the Pi
2. Cross-build the poller image for arm64 on the Windows dev machine and push it to the registry
3. Deploy the full app stack (InfluxDB + Grafana + poller) as a Portainer stack pulling from that registry

## Constraints & Decisions

- **Access method:** Portainer API only (user provides an API access token + Portainer URL). No SSH to the Pi.
- **Registry security:** Plain HTTP (Option A, chosen over self-signed TLS and build-on-Pi alternatives).
  - Windows pushes to `192.168.0.104:5000` — requires a one-time `insecure-registries` entry in Docker Desktop's engine config.
  - The Pi pulls via `localhost:5000` — Docker trusts localhost registries by default, so **no daemon config change is needed on the Pi**. This is why the compose file references `localhost:5000/...` while pushes target `192.168.0.104:5000/...` (the registry stores images by name; the host part is only routing).
  - Accepted trade-off: unencrypted/unauthenticated registry, acceptable on a private home LAN.
- **Build:** `docker buildx build --platform linux/arm64` on the Windows machine (Docker Desktop 28.x with buildx v0.26 confirmed available).
- **Secrets:** `QINGPING_APP_KEY` / `QINGPING_APP_SECRET` from the local `.env` are passed as Portainer stack environment variables — never baked into the image.

## Components

### 1. Registry stack (Portainer stack `registry`)

```yaml
services:
  registry:
    image: registry:2
    ports:
      - "5000:5000"
    volumes:
      - registry_data:/var/lib/registry
    environment:
      - REGISTRY_STORAGE_DELETE_ENABLED=true
    restart: unless-stopped
volumes:
  registry_data:
```

### 2. Windows push setup (one-time)

Add to Docker Desktop engine config and restart Docker Desktop:

```json
{ "insecure-registries": ["192.168.0.104:5000"] }
```

### 3. Build & push

```
docker buildx build --platform linux/arm64 \
  -t 192.168.0.104:5000/qingping-poller:latest --push ./poller
```

### 4. App stack (Portainer stack `qingping`)

Existing `docker-compose.portainer.yml` with one change: poller image becomes
`localhost:5000/qingping-poller:latest`. Stack is created fresh or updated depending
on what the Portainer API reports (current state on the Pi is unknown).

## Error handling

- If the Portainer API reports existing stacks/containers for this project, update rather than create (avoid name/port conflicts).
- Port 5000 conflict on the Pi → surface to user, choose another port.
- Buildx push failures typically mean the insecure-registries entry isn't active yet (Docker Desktop not restarted).

## Verification

1. `curl http://192.168.0.104:5000/v2/_catalog` lists `qingping-poller`
2. Portainer API shows registry + app stack containers running
3. Poller container logs show a successful poll cycle
4. Grafana reachable at `http://192.168.0.104:3000`

## Out of scope

- TLS / authentication for the registry (can be added later without redoing anything else)
- Image garbage collection / retention policy
- CI automation of the build-push-deploy loop

# Pi Registry + Portainer Deployment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deploy a private Docker registry to the Raspberry Pi via Portainer, push an arm64 build of the poller to it, and deploy the full app stack from that registry.

**Architecture:** Two Portainer stacks on the Pi (endpoint id 3): `registry` (registry:2 on port 5000) and `qingping` (InfluxDB + Grafana + poller). The poller image is cross-built on Windows with buildx, pushed to `192.168.0.104:5000`, and pulled by the Pi as `localhost:5000/qingping-poller:latest` (localhost registries need no insecure-registry config on the Pi).

**Tech Stack:** Docker Desktop + buildx (Windows), Portainer CE REST API, registry:2, docker-compose.

**Secrets (NOT in this file):** The Portainer API token is provided interactively in the session (referred to below as `$token`). `QINGPING_APP_KEY` / `QINGPING_APP_SECRET` are read from the local `.env` at execution time.

**Known state (verified 2026-06-03):** Portainer endpoint id = `3` (name `local`). No stacks exist; only the Portainer container runs. Ports 5000/3000/8086 are free.

---

### Task 1: Allow Windows Docker to push to the HTTP registry

**Files:**
- Modify: `C:\Users\alex1\.docker\daemon.json` (Docker Desktop Linux-engine config; create if missing)

- [ ] **Step 1: Read current daemon.json**

Read `C:\Users\alex1\.docker\daemon.json`. If absent, treat as `{}`.

- [ ] **Step 2: Merge in the insecure-registries entry (preserve existing keys)**

```powershell
$p = "$env:USERPROFILE\.docker\daemon.json"
$cfg = (Test-Path $p) ? (Get-Content $p -Raw | ConvertFrom-Json -AsHashtable) : @{}
$list = @($cfg['insecure-registries']) + '192.168.0.104:5000' | Where-Object { $_ } | Select-Object -Unique
$cfg['insecure-registries'] = $list
$cfg | ConvertTo-Json -Depth 10 | Set-Content $p -Encoding utf8NoBOM
```

- [ ] **Step 3: Restart Docker Desktop**

```powershell
Get-Process 'Docker Desktop' -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Process "C:\Program Files\Docker\Docker\Docker Desktop.exe"
```

If this fails or Docker doesn't come back, ask the user to restart Docker Desktop from the tray icon instead. **Do not proceed while the engine is down.**

- [ ] **Step 4: Verify the setting is active**

Poll until the engine is up, then check:

```powershell
docker info --format '{{json .RegistryConfig.IndexConfigs}}'
```

Expected: output contains `192.168.0.104:5000` with `"Secure":false`.

---

### Task 2: Deploy the registry stack via Portainer API

**Files:**
- Create: `deploy/registry-stack.yml` (kept in repo for reproducibility)

- [ ] **Step 1: Write `deploy/registry-stack.yml`**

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

- [ ] **Step 2: Create the stack via the Portainer API**

```powershell
$headers = @{ 'X-API-Key' = $token }
$body = @{
  name             = 'registry'
  stackFileContent = (Get-Content deploy/registry-stack.yml -Raw)
  env              = @()
} | ConvertTo-Json -Depth 5
Invoke-RestMethod -Method Post -Uri 'https://192.168.0.104:9443/api/stacks/create/standalone/string?endpointId=3' `
  -Headers $headers -ContentType 'application/json' -Body $body -SkipCertificateCheck
```

If the endpoint returns 404 (older Portainer), use the legacy route instead:
`POST https://192.168.0.104:9443/api/stacks?type=2&method=string&endpointId=3` (same body).

Expected: JSON response with the new stack `Id` and `Name: registry`.

- [ ] **Step 3: Verify the registry answers**

```powershell
Invoke-RestMethod -Uri 'http://192.168.0.104:5000/v2/_catalog'
```

Expected: `{"repositories":[]}`. (Image pull on the Pi may take a minute — retry a few times before declaring failure.)

- [ ] **Step 4: Commit**

```bash
git add deploy/registry-stack.yml
git commit -m "Add registry stack compose for Portainer deployment"
```

---

### Task 3: Build and push the arm64 poller image

**Files:** none modified (uses existing `poller/Dockerfile`)

- [ ] **Step 1: Build for linux/arm64 and push in one step**

```powershell
docker buildx build --platform linux/arm64 -t 192.168.0.104:5000/qingping-poller:latest --push ./poller
```

Expected: build succeeds, final lines show `pushing manifest ... done`.
If push fails with `http: server gave HTTP response to HTTPS client`, Task 1's restart didn't take effect — re-verify Task 1 Step 4.

- [ ] **Step 2: Verify the image is in the registry**

```powershell
Invoke-RestMethod -Uri 'http://192.168.0.104:5000/v2/_catalog'
Invoke-RestMethod -Uri 'http://192.168.0.104:5000/v2/qingping-poller/tags/list'
```

Expected: catalog lists `qingping-poller`; tags list contains `latest`.

---

### Task 4: Point the Portainer compose at the local registry

**Files:**
- Modify: `docker-compose.portainer.yml:43`

- [ ] **Step 1: Change the poller image reference**

In `docker-compose.portainer.yml`, change:

```yaml
    image: 192.168.0.104:5000/qingping-poller:latest
```

to:

```yaml
    image: localhost:5000/qingping-poller:latest
```

(The Pi pulls from its own registry via localhost — Docker permits HTTP to localhost without daemon config.)

- [ ] **Step 2: Commit**

```bash
git add docker-compose.portainer.yml
git commit -m "Pull poller image via localhost registry on the Pi"
```

---

### Task 5: Deploy the app stack via Portainer API

**Files:** none modified (uses `docker-compose.portainer.yml` and local `.env`)

- [ ] **Step 1: Read secrets from local `.env`**

Read `QINGPING_APP_KEY` and `QINGPING_APP_SECRET` values from `D:\projects\qingping-influxdb-poller\.env`. Never print them in output; never write them to any committed file.

- [ ] **Step 2: Create the `qingping` stack with env vars**

```powershell
$headers = @{ 'X-API-Key' = $token }
$body = @{
  name             = 'qingping'
  stackFileContent = (Get-Content docker-compose.portainer.yml -Raw)
  env              = @(
    @{ name = 'QINGPING_APP_KEY';    value = $appKey },
    @{ name = 'QINGPING_APP_SECRET'; value = $appSecret }
  )
} | ConvertTo-Json -Depth 5
Invoke-RestMethod -Method Post -Uri 'https://192.168.0.104:9443/api/stacks/create/standalone/string?endpointId=3' `
  -Headers $headers -ContentType 'application/json' -Body $body -SkipCertificateCheck
```

Expected: JSON response with `Name: qingping`. First deploy pulls influxdb/grafana from Docker Hub — allow a few minutes.

- [ ] **Step 3: Verify all containers are running**

```powershell
$headers = @{ 'X-API-Key' = $token }
(Invoke-RestMethod -Uri 'https://192.168.0.104:9443/api/endpoints/3/docker/containers/json' -Headers $headers -SkipCertificateCheck) |
  ForEach-Object { "$($_.Names -join ',') $($_.State) $($_.Status)" }
```

Expected: `qingping-influxdb-1`, `qingping-grafana-1`, `qingping-poller-1` (names may vary slightly) all `running`, plus `registry` and `portainer`.

- [ ] **Step 4: Check poller logs for a successful poll**

```powershell
$headers = @{ 'X-API-Key' = $token }
$poller = (Invoke-RestMethod -Uri 'https://192.168.0.104:9443/api/endpoints/3/docker/containers/json' -Headers $headers -SkipCertificateCheck) |
  Where-Object { ($_.Names -join ',') -match 'poller' }
Invoke-RestMethod -Uri "https://192.168.0.104:9443/api/endpoints/3/docker/containers/$($poller.Id)/logs?stdout=true&stderr=true&tail=50" `
  -Headers $headers -SkipCertificateCheck
```

Expected: log lines showing a poll cycle completing and a write to InfluxDB, no auth errors. (If the poller logs `401 Unauthorized`, the Qingping credentials passed in Step 2 are wrong.)

- [ ] **Step 5: Verify Grafana responds**

```powershell
Invoke-RestMethod -Uri 'http://192.168.0.104:3000/api/health'
```

Expected: JSON with `"database": "ok"`.

---

## Self-review notes

- Spec coverage: registry stack (Task 2), Windows insecure-registries (Task 1), build & push (Task 3), localhost image reference (Task 4), app stack + secrets via stack env (Task 5), all four verification points (Tasks 2/3/5). Out-of-scope items (TLS, GC, CI) not planned — matches spec.
- Secrets: token and Qingping credentials are session-only; nothing secret is committed.
- Naming consistent: stack names `registry` / `qingping`, image `qingping-poller:latest` throughout.

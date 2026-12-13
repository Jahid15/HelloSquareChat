# Deployment

The project runs in three places:

| Where | Used for |
|---|---|
| **Local PC** (Windows, Ryzen 5 3600, 32 GB, GTX 1050 Ti) | Development, building indexes with the full PyTorch models, ONNX export, tests, load tests |
| **Kaggle** (free GPU) | Optional: heavier experiments, e.g. comparing larger embedding models on the test set |
| **Alibaba Cloud ECS** (2 vCPU, 1 GB RAM) | Production: PostgreSQL + backend + dashboard + HTTPS, receives Meta webhooks 24/7 |

Render's free tier was considered but rejected for the backend. It has 512 MB RAM, and free
services sleep after 15 minutes idle, so the first Messenger message after a pause would wait
~1 minute for a cold start (Meta expects webhook answers within seconds).

## How the images get to the server

The backend image is built in two stages: stage 1 installs PyTorch and exports the int8 ONNX
models; stage 2 contains only the runtime (no PyTorch). Stage 1 needs more than 1 GB of RAM, so the
server does **not** build images. GitHub Actions (`.github/workflows/docker.yml`) builds both images
on every push to `main` and publishes them to GitHub Container Registry (GHCR). The server pulls.

```
git push  ->  GitHub Actions: tests + build images  ->  ghcr.io/<user>/<repo>-backend, -frontend
                                                              |
Alibaba server:  docker compose pull && up -d  <--------------+
```

## 1. Prepare the server (once)

Ubuntu 22.04/24.04 on the ECS instance. In the Alibaba Cloud console, **security group**: allow
inbound TCP 22 (SSH; restrict to your IP if possible), 80 and 443.

```bash
ssh root@<server-ip>

# 2 GB swap file: 1 GB RAM is tight while containers start
fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab
sysctl vm.swappiness=10 && echo 'vm.swappiness=10' >> /etc/sysctl.conf

# Docker
curl -fsSL https://get.docker.com | sh
```

## 2. Domain and HTTPS

Meta only sends webhooks to **HTTPS** URLs with a valid certificate. Caddy (in the production
compose file) gets a free Let's Encrypt certificate automatically. You need a host name that points
to the server's public IP:

- **Own domain:** add an `A` record, e.g. `shop.example.com → <server-ip>`.
- **No domain:** use `<ip-with-dashes>.sslip.io`, e.g. `47-74-10-20.sslip.io`, which resolves to
  `47.74.10.20` with no setup.

## 3. Get the code and configuration onto the server

```bash
git clone https://github.com/Jahid15/HelloSquareChat.git /opt/hellosquarechat
cd /opt/hellosquarechat

cp deploy/.env.example deploy/.env       # IMAGE_PREFIX, DOMAIN, POSTGRES_PASSWORD
cp backend/.env.example backend/.env     # ANTHROPIC_API_KEY, ADMIN_PASSWORD, META_* keys
nano deploy/.env backend/.env
chmod 600 deploy/.env backend/.env

# the backend container runs as user id 1000 and writes uploads and indexes in data/
mkdir -p data/uploads data/index && chown -R 1000:1000 data
```

If the GHCR packages are private, log in once with a GitHub token that has `read:packages`:
`echo <token> | docker login ghcr.io -u <github-user> --password-stdin`. Or make both packages
public in GitHub → Packages → Package settings.

## 4. Start

```bash
cd /opt/hellosquarechat
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env pull
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env up -d
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env logs -f backend
```

On first start the backend imports the demo shop into the knowledge base and builds the FAISS indexes (a few seconds with ONNX). After that, use *Knowledge → Build vector database* in the dashboard. Speech-to-text (Whisper) does not run on the 1 GB server: transcribe videos on the local PC or type the transcript in the dashboard.
Then open `https://<DOMAIN>` (dashboard) and `https://<DOMAIN>/chat` (test chat), and check
`https://<DOMAIN>/api/health`.

## 5. Update

```bash
cd /opt/hellosquarechat && git pull
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env pull
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env up -d
```

After changing products, policies, FAQ or media, rebuild the indexes:

```bash
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env exec backend python -m scripts.build_index
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env restart backend
```

## 6. Memory budget (1 GB)

| Container | Limit | Typical |
|---|---|---|
| backend (FastAPI + int8 ONNX models) | 650 MB | ~440 MB |
| PostgreSQL (shared_buffers 32 MB) | 160 MB | ~40–80 MB |
| nginx (dashboard) | 48 MB | ~5 MB |
| Caddy (HTTPS) | 64 MB | ~20 MB |
| Swap | 2 GB | covers start-up peaks |

Check with `docker stats --no-stream` and `free -m`.

## 7. Backups

```bash
# database dump, daily via cron
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env exec -T db pg_dump -U shop shop | gzip > /root/backup-$(date +%F).sql.gz
```

Also keep `data/uploads` (customer pictures) if needed.

## Running locally with Docker

Needs Docker Desktop. `docker compose up --build` in the project root builds everything locally
(PostgreSQL + backend + nginx on <http://localhost:8080>). The first build downloads PyTorch and
the models for the export stage.

## Exposing the local PC to Meta for testing (before the server is ready)

```bash
cloudflared tunnel --url http://localhost:8000      # prints https://<random>.trycloudflare.com
```

Use `https://<random>.trycloudflare.com/webhooks/messenger` as the callback URL. The URL changes
every time the tunnel restarts.

# Deployment guide (Linux)

## Requirements

The application runs on Ubuntu 22.04 LTS with at least 4 CPU cores, 8 GB RAM and 100 GB SSD. Docker 24 and Docker Compose v2 must be installed.

## Installation

Copy `docker-compose.yml` and `.env` to `/opt/shop`. Set `DATABASE_URL`, `SECRET_KEY` and `PUBLIC_URL` in `.env`. Start everything with `docker compose up -d`. The web interface listens on port 8443 over HTTPS.

## Backups

A backup of the PostgreSQL database is created every 6 hours by the `backup` container and kept for 14 days in `/opt/shop/backups`. Copy backups to another machine at least once a week: a backup on the same disk does not protect against disk failure.

## Upgrades

To upgrade, run `docker compose pull` and then `docker compose up -d`. Database migrations run automatically on start. Always take a manual backup before upgrading, and read the release notes for breaking changes.

## Monitoring

The `/health` endpoint returns HTTP 200 when the application and the database are reachable. Point your uptime monitor at `https://<host>:8443/health` and alert after two failed checks in a row.

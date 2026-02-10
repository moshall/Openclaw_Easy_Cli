# Claw Commander

A TUI-style management script for OpenClaw. Designed for Docker/host environments to manage providers, models, routing, memory embeddings, and web search configs.

## ✅ What this script does
- Manage providers, accounts, models, and routing
- Configure embeddings (memorySearch)
- Configure web search providers (Brave / Perplexity)
- Maintain backups of OpenClaw config

## ⚠️ Security Notice
- This script **reads** OpenClaw sensitive files (e.g. auth profiles). It does **not** print or upload keys, but you should review the code before publishing.
- No API keys are hard-coded in the script.

## Default Path Dependencies
The script assumes these defaults (OpenClaw standard layout):

- OpenClaw config: `/root/.openclaw/openclaw.json`
- Backups: `/root/.openclaw/backups`
- Auth profiles: `/root/.openclaw/agents/main/agent/auth-profiles.json`
- Env file: `/root/.openclaw/.env`
- Env template: `/root/.openclaw/workspace/templates/openclaw.env.example`

## ✅ Customize Paths via ENV (recommended)
You can override the defaults with environment variables:

```bash
export OPENCLAW_CONFIG_PATH=/path/to/openclaw.json
export OPENCLAW_BACKUP_DIR=/path/to/backups
export OPENCLAW_AUTH_PROFILES_PATH=/path/to/auth-profiles.json
export OPENCLAW_ENV_PATH=/path/to/.env
export OPENCLAW_ENV_TEMPLATE_PATH=/path/to/openclaw.env.example
```

## Requirements
- Linux / Docker environment
- `openclaw` CLI installed and reachable (`/usr/local/bin/openclaw` by default)
- Python 3.8+

## Run

### On host
```bash
python3 claw-commander.py
```

### Inside Docker container
```bash
docker exec -it [container_name] python3 /root/.openclaw/workspace/claw-commander.py
```

## Notes
- If you run inside Docker, make sure the container has access to the OpenClaw state directory.
- If you run on host, adjust the paths via ENV to match your local OpenClaw state.

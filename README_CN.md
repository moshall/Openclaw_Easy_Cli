# Claw Commander

OpenClaw 的 TUI（文本用户界面）管理脚本。专为 Docker/宿主环境设计，用于管理供应商、模型、路由、记忆嵌入和 Web 搜索配置。

## ✅ 脚本功能
- 管理供应商、账户、模型和路由
- 配置嵌入模型（memorySearch）
- 配置网络搜索供应商（Brave / Perplexity）
- 维护 OpenClaw 配置的备份

## ⚠️ 安全声明
- 本脚本**读取** OpenClaw 敏感文件（如认证配置文件）。它**不会**打印或上传密钥，但在发布前您应审查代码。
- 脚本中未硬编码任何 API 密钥。

## 默认路径依赖
脚本假定使用以下默认路径（OpenClaw 标准布局）：

- OpenClaw 配置：`/root/.openclaw/openclaw.json`
- 备份目录：`/root/.openclaw/backups`
- 认证配置：`/root/.openclaw/agents/main/agent/auth-profiles.json`
- 环境变量文件：`/root/.openclaw/.env`
- 环境变量模板：`/root/.openclaw/workspace/templates/openclaw.env.example`

## ✅ 通过环境变量自定义路径（推荐）
您可以通过环境变量覆盖默认路径：

```bash
export OPENCLAW_CONFIG_PATH=/path/to/openclaw.json
export OPENCLAW_BACKUP_DIR=/path/to/backups
export OPENCLAW_AUTH_PROFILES_PATH=/path/to/auth-profiles.json
export OPENCLAW_ENV_PATH=/path/to/.env
export OPENCLAW_ENV_TEMPLATE_PATH=/path/to/openclaw.env.example
```

## 环境要求
- Linux / Docker 环境
- 已安装 `openclaw` CLI 且可访问（默认路径：`/usr/local/bin/openclaw`）
- Python 3.8+

## 运行方式

### 宿主机运行
```bash
python3 claw-commander.py
```

### Docker 容器内运行
```bash
docker exec -it [容器名] python3 /root/.openclaw/workspace/claw-commander.py
```

## 注意事项
- 如果在 Docker 内运行，请确保容器可以访问 OpenClaw 状态目录。
- 如果在宿主机上运行，请通过环境变量调整路径以匹配您本地的 OpenClaw 状态路径。

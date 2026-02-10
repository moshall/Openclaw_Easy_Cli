#!/usr/bin/env python3
import os
import subprocess
import json
import sys
import getpass
from datetime import datetime

# --- User Configuration ---
MANUAL_OPENCLAW_PATH = "/usr/local/bin/openclaw" 
# 默认路径（可通过环境变量覆盖）
CONFIG_PATH = os.environ.get("OPENCLAW_CONFIG_PATH", "/root/.openclaw/openclaw.json")
BACKUP_DIR = os.environ.get("OPENCLAW_BACKUP_DIR", "/root/.openclaw/backups")
AUTH_PROFILES_PATH = os.environ.get("OPENCLAW_AUTH_PROFILES_PATH", "/root/.openclaw/agents/main/agent/auth-profiles.json")
ENV_PATH = os.environ.get("OPENCLAW_ENV_PATH", "/root/.openclaw/.env")
ENV_TEMPLATE_PATH = os.environ.get("OPENCLAW_ENV_TEMPLATE_PATH", "/root/.openclaw/workspace/templates/openclaw.env.example")
VERSION = "v1.6.1-CLI-Native"
# --------------------------

class ClawConfig:
    """处理 OpenClaw 配置文件的底层逻辑"""
    def __init__(self, path):
        self.path = path
        self.data = {}
        self._model_catalog = None  # 缓存模型目录
        self.load()

    def load(self):
        try:
            if os.path.exists(self.path):
                with open(self.path, 'r') as f:
                    self.data = json.load(f)
            else:
                self.data = {}
        except Exception as e:
            print(f"加载配置失败: {e}")
            self.data = {}

    def save(self):
        try:
            backup_config()
            with open(self.path, 'w') as f:
                json.dump(self.data, f, indent=2)
            return True
        except Exception as e:
            print(f"保存配置失败: {e}")
            return False

    def update_subagent_global(self, allow_agents=None, max_concurrent=None):
        """更新子 Agent 全局策略 - 使用 CLI"""
        success = True
        
        if allow_agents is not None:
            # 使用 CLI 设置 allowAgents
            allow_json = json.dumps(allow_agents)
            _, _, retcode = run_cli(["config", "set", "agents.list[0].subagents.allowAgents", allow_json, "--json"])
            if retcode != 0:
                success = False
        
        if max_concurrent is not None:
            # 使用 CLI 设置 maxConcurrent
            _, _, retcode = run_cli(["config", "set", "agents.defaults.subagents.maxConcurrent", str(max_concurrent), "--json"])
            if retcode != 0:
                success = False
        
        # 刷新本地缓存
        self.load()
        return success

    def get_subagent_status(self):
        """获取当前子 Agent 策略状态"""
        defaults = self.data.get("agents", {}).get("defaults", {}).get("subagents", {})
        max_c = defaults.get("maxConcurrent", 8)
        
        allow_agents = []
        for agent in self.data.get("agents", {}).get("list", []):
            if agent.get("id") == "main":
                allow_agents = agent.get("subagents", {}).get("allowAgents", [])
        
        is_enabled = len(allow_agents) > 0
        return {
            "enabled": is_enabled,
            "allowAgents": allow_agents,
            "maxConcurrent": max_c
        }

    def get_profiles_by_provider(self):
        """按服务商归类账号池"""
        profiles = self.data.get("auth", {}).get("profiles", {})
        pool = {}
        for key, info in profiles.items():
            provider = info.get("provider", "unknown")
            if provider not in pool:
                pool[provider] = []
            info['_key'] = key 
            pool[provider].append(info)
        return pool

    def get_models_by_provider(self):
        """按服务商归类模型资产"""
        models = self.data.get("agents", {}).get("defaults", {}).get("models", {})
        pool = {}
        for full_name, info in models.items():
            if "/" in full_name:
                provider = full_name.split("/")[0]
                model_name = full_name.split("/", 1)[1]
            else:
                provider = info.get("provider", "其他")
                model_name = full_name
            
            if provider not in pool:
                pool[provider] = []
            
            model_info = {
                '_full_name': full_name,
                '_display_name': model_name,
                '_provider': provider
            }
            model_info.update(info)
            pool[provider].append(model_info)
        return pool
    
    def get_all_models_flat(self):
        """获取所有已激活模型的扁平列表"""
        result = []
        for provider, models in self.get_models_by_provider().items():
            for m in models:
                result.append({
                    'full_name': m['_full_name'],
                    'display': f"[{m['_provider']}] {m['_display_name']}"
                })
        return result

def clear_screen():
    os.system('clear')

def run_command(cmd, capture=True, shell=True):
    """执行命令
    
    当 cmd 是 list 且 shell=True 时，会转换为字符串（可能有引号问题）
    建议：对于参数中包含特殊字符的命令，传入 list 并设置 shell=False
    """
    if isinstance(cmd, list) and shell:
        # 简单转换，可能对特殊字符有问题
        cmd = " ".join(f'"{c}"' if " " in c else c for c in cmd)
    try:
        if capture:
            result = subprocess.run(cmd, capture_output=True, text=True, shell=shell)
            return result.stdout.strip(), result.stderr.strip(), result.returncode
        else:
            result = subprocess.run(cmd, shell=shell)
            return "", "", result.returncode
    except Exception as e:
        return "", str(e), 1

def run_cli(args):
    """执行 openclaw CLI 命令（安全版，不走 shell）
    
    Args:
        args: 命令参数列表，如 ["config", "set", "path", "value", "--json"]
    
    Returns:
        (stdout, stderr, returncode) tuple
    """
    cmd = [OPENCLAW_BIN] + args
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, shell=False)
        return result.stdout.strip(), result.stderr.strip(), result.returncode
    except Exception as e:
        return "", str(e), 1


def get_models_providers():
    """读取 models.providers 配置（优先 CLI）"""
    out, _, code = run_cli(["config", "get", "models.providers", "--json"])
    if code == 0 and out:
        try:
            return json.loads(out)
        except Exception:
            return {}
    return {}


def set_models_providers(providers_dict):
    payload = json.dumps(providers_dict or {})
    _, _, retcode = run_cli(["config", "set", "models.providers", payload, "--json"])
    return retcode == 0


def set_model_config(model_key, config_dict):
    """安全设置模型配置（避免 JSON5 解析问题）"""
    _, _, retcode = run_cli(["config", "set", f'agents.defaults.models["{model_key}"]', "{}", "--json"])
    if retcode != 0:
        return False
    for k, v in (config_dict or {}).items():
        path = f'agents.defaults.models["{model_key}"].{k}'
        if isinstance(v, (dict, list)):
            payload = json.dumps(v)
            _, _, retcode = run_cli(["config", "set", path, payload, "--json"])
        elif isinstance(v, bool):
            _, _, retcode = run_cli(["config", "set", path, "true" if v else "false"])
        else:
            _, _, retcode = run_cli(["config", "set", path, str(v)])
        if retcode != 0:
            return False
    return True


def sanitize_quoted_model_keys():
    """修复模型 key 被错误加引号的情况（直接修配置文件）"""
    cfg.load()
    models = cfg.data.get("agents", {}).get("defaults", {}).get("models", {})
    bad_keys = [k for k in models.keys() if k.startswith('"') and k.endswith('"')]
    if not bad_keys:
        return False
    # 直接编辑配置文件，避免 CLI path 无法定位含引号 key
    try:
        with open(CONFIG_PATH, 'r') as f:
            data = json.load(f)
        models = data.get("agents", {}).get("defaults", {}).get("models", {})
        for bad in bad_keys:
            clean = bad.strip('"')
            if clean not in models:
                models[clean] = models.get(bad, {})
            if bad in models:
                del models[bad]
        backup_config()
        with open(CONFIG_PATH, 'w') as f:
            json.dump(data, f, indent=2)
        cfg.load()
        return True
    except Exception:
        return False

def show_header(title):
    clear_screen()
    print("=" * 55)
    print(f" {title} ".center(55, "="))
    print(f" (Bretta {VERSION}) ".center(55, "-"))
    print("=" * 55)
    print()


def normalize_provider_name(name: str) -> str:
    name = (name or "").strip()
    if len(name) >= 2 and name[0] == '"' and name[-1] == '"':
        name = name[1:-1].strip()
    return name

def pause():
    input("\n按回车键继续...")

def backup_config():
    if not os.path.exists(BACKUP_DIR):
        os.makedirs(BACKUP_DIR)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = f"{BACKUP_DIR}/openclaw_{timestamp}.json.bak"
    run_command(["cp", CONFIG_PATH, backup_path])
    return backup_path

def get_openclaw_bin():
    if MANUAL_OPENCLAW_PATH and os.path.exists(MANUAL_OPENCLAW_PATH):
        return MANUAL_OPENCLAW_PATH
    for path in ["/usr/local/bin/openclaw", "/usr/bin/openclaw"]:
        if os.path.exists(path): return path
    return "openclaw"

OPENCLAW_BIN = get_openclaw_bin()
cfg = ClawConfig(CONFIG_PATH)

# --- CLI 数据获取 ---
def fetch_provider_list():
    """从 CLI 获取支持的服务商列表"""
    stdout, _, code = run_command(f"{OPENCLAW_BIN} models list --all --json")
    if code == 0:
        try:
            data = json.loads(stdout)
            providers = set()
            for m in data.get("models", []):
                key = m.get("key", "")
                if "/" in key:
                    providers.add(key.split("/")[0])
            return sorted(list(providers))
        except:
            pass
    return []

def fetch_models_for_provider(provider):
    """从 CLI 获取指定服务商的可用模型列表"""
    stdout, _, code = run_command(f"{OPENCLAW_BIN} models list --all --provider {provider} --json")
    if code == 0:
        try:
            data = json.loads(stdout)
            models = []
            for m in data.get("models", []):
                models.append({
                    'key': m.get('key'),
                    'name': m.get('name'),
                    'available': m.get('available', False)
                })
            return models
        except:
            pass
    return []

def fetch_model_status():
    """从 CLI 获取模型状态（含用量信息）"""
    stdout, _, code = run_command(f"{OPENCLAW_BIN} models status --json")
    if code == 0:
        try:
            return json.loads(stdout)
        except:
            pass
    return {}

# --- 模块一：资源库 (Inventory) ---
def resource_inventory():
    while True:
        cfg.load()
        show_header("⚙️ 资源库 (Inventory)")
        profiles = cfg.get_profiles_by_provider()
        models = cfg.get_models_by_provider()
        
        all_providers = sorted(list(set(list(profiles.keys()) + list(models.keys()))))
        
        providers_cfg = get_models_providers()
        print(f"{'服务商':<20} | {'认证授权':<6} | {'配置Key':<6} | {'模型':<4}")
        print("-" * 55)
        for i, p in enumerate(all_providers):
            p_count = len(profiles.get(p, []))
            m_count = len(models.get(p, []))
            cfg_count = 1 if p in providers_cfg and providers_cfg.get(p, {}).get('apiKey') else 0
            print(f"{i+1}. {p:<17} | {p_count:<6} | {cfg_count:<6} | {m_count:<4}")
        
        print("\n[N] 添加新服务商 (从官方列表)")
        print("[C] 添加自定义服务商")
        print("[E] 向量化/记忆检索配置 (Embeddings)")
        print("[0] 返回主菜单")
        choice = input("\n请选择: ").lower()
        
        if choice == "0": break
        elif choice == "n":
            add_official_provider()
        elif choice == "c":
            add_custom_provider()
        elif choice == "e":
            embeddings_config_menu()
        elif choice.isdigit():
            idx = int(choice) - 1
            if 0 <= idx < len(all_providers):
                manage_provider(all_providers[idx])

def add_official_provider():
    show_header("添加服务商 (官方支持)")
    print("⏳ 正在获取 OpenClaw 支持的服务商列表...")
    providers = fetch_provider_list()
    
    if not providers:
        print("❌ 无法获取服务商列表，请检查网络或手动添加。")
        pause()
        return
    
    # 分页显示，每页 15 个
    page_size = 15
    page = 0
    while True:
        show_header("添加服务商 (官方支持)")
        start = page * page_size
        end = min(start + page_size, len(providers))
        
        for i, p in enumerate(providers[start:end]):
            print(f"{i+1:>2}. {p}")
        
        print(f"\n--- 第 {page+1}/{(len(providers)-1)//page_size + 1} 页 ---")
        print("[N] 下一页  [P] 上一页  [0] 取消")
        
        choice = input("\n请选择服务商编号: ").lower()
        if choice == "0": return
        elif choice == "n" and end < len(providers):
            page += 1
        elif choice == "p" and page > 0:
            page -= 1
        elif choice.isdigit():
            idx = int(choice) - 1
            if 0 <= idx < (end - start):
                selected = providers[start + idx]
                manage_provider(selected)
                return

# 已知的 API Key 类型服务商映射 (对应 onboard --auth-choice)
API_KEY_PROVIDERS = {
    "openai": "openai-api-key",
    "anthropic": "token",  # 使用通用 token 方式
    "openrouter": "openrouter-api-key",
    "gemini": "gemini-api-key",
    "google-gemini-cli": "gemini-api-key",
    "zai": "zai-api-key",
    "xiaomi": "xiaomi-api-key",
    "minimax": "minimax-api",
    "minimax-cn": "minimax-api",
    "moonshot": "moonshot-api-key",
    "kimi-coding": "kimi-code-api-key",
    "opencode": "opencode-zen",
    "groq": "token",
    "mistral": "token",
    "xai": "token",
    "cerebras": "token",
    "huggingface": "token",
}

# 无效 token 值的黑名单 (CLI bug 产生的垃圾值)
INVALID_TOKEN_PATTERNS = [
    "Symbol(clack:cancel)",
    "Symbol(clack:",
    "undefined",
    "null",
    "",
]

def sanitize_auth_profiles(provider_name=None):
    """检查并清理无效的 auth profile 条目
    
    Args:
        provider_name: 如果指定，只检查该 provider 的条目
    
    Returns:
        list: 被清理的条目 key 列表
    """
    cleaned = []
    try:
        if not os.path.exists(AUTH_PROFILES_PATH):
            return cleaned
        
        with open(AUTH_PROFILES_PATH, 'r') as f:
            data = json.load(f)
        
        profiles = data.get("profiles", {})
        keys_to_remove = []
        
        for key, profile in profiles.items():
            # 如果指定了 provider，只检查匹配的
            if provider_name and profile.get("provider") != provider_name:
                continue
            
            # 检查 token 类型的 profile
            if profile.get("type") == "token":
                token_val = profile.get("token", "")
                # 检查是否是无效值
                for pattern in INVALID_TOKEN_PATTERNS:
                    if pattern and pattern in str(token_val):
                        keys_to_remove.append(key)
                        break
                # 空 token 也无效
                if not token_val or str(token_val).strip() == "":
                    if key not in keys_to_remove:
                        keys_to_remove.append(key)
        
        # 执行清理
        if keys_to_remove:
            for key in keys_to_remove:
                del profiles[key]
                cleaned.append(key)
            
            # 保存修改
            with open(AUTH_PROFILES_PATH, 'w') as f:
                json.dump(data, f, indent=2)
    
    except Exception as e:
        print(f"⚠️ 清理 auth profiles 时出错: {e}")
    
    return cleaned


def get_memory_search_config():
    cfg.load()
    return cfg.data.get("memorySearch", {}) or {}


def read_env_keys():
    keys = {}
    if not os.path.exists(ENV_PATH):
        return keys
    try:
        with open(ENV_PATH, "r") as f:
            for line in f.read().splitlines():
                s = line.strip()
                if not s or s.startswith("#") or "=" not in s:
                    continue
                k, v = s.split("=", 1)
                keys[k.strip()] = v.strip()
    except Exception:
        return {}
    return keys


def clear_memory_search_config(clear_provider=False):
    if clear_provider:
        run_cli(["config", "unset", "memorySearch.provider"])
    run_cli(["config", "unset", "memorySearch.local"])
    run_cli(["config", "unset", "memorySearch.remote"])


def write_env_template(to_env=True):
    template = """# OpenClaw Embeddings API Keys\n# 选择一项或多项（按你配置的 provider 使用）\n\n# OpenAI embeddings\nOPENAI_API_KEY=sk-...\n\n# Gemini embeddings\nGEMINI_API_KEY=...\n\n# Voyage embeddings\nVOYAGE_API_KEY=...\n\n# 可选：自定义 OpenAI 兼容端点（仅当 memorySearch.remote.baseUrl 配置时）\n# OPENAI_API_KEY=sk-...\n"""

    # 确保模板目录存在
    tpl_dir = os.path.dirname(ENV_TEMPLATE_PATH)
    if not os.path.exists(tpl_dir):
        os.makedirs(tpl_dir, exist_ok=True)

    try:
        with open(ENV_TEMPLATE_PATH, "w") as f:
            f.write(template)
    except Exception as e:
        print(f"⚠️ 写入模板失败: {e}")
        return False

    if not to_env:
        return True

    # 写入 ~/.openclaw/.env
    try:
        if os.path.exists(ENV_PATH):
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup_path = f"{ENV_PATH}.{timestamp}.bak"
            run_command(["cp", ENV_PATH, backup_path])
        with open(ENV_PATH, "w") as f:
            f.write(template)
        return True
    except Exception as e:
        print(f"⚠️ 写入 .env 失败: {e}")
        return False


def set_env_key(key, value):
    if not key:
        return False
    try:
        lines = []
        if os.path.exists(ENV_PATH):
            with open(ENV_PATH, "r") as f:
                lines = f.read().splitlines()
        updated = False
        new_lines = []
        for line in lines:
            if line.strip().startswith(f"{key}="):
                new_lines.append(f"{key}={value}")
                updated = True
            else:
                new_lines.append(line)
        if not updated:
            if new_lines and new_lines[-1].strip() != "":
                new_lines.append("")
            new_lines.append(f"{key}={value}")
        # 确保目录存在
        env_dir = os.path.dirname(ENV_PATH)
        if env_dir and not os.path.exists(env_dir):
            os.makedirs(env_dir, exist_ok=True)
        with open(ENV_PATH, "w") as f:
            f.write("\n".join(new_lines) + "\n")
        return True
    except Exception as e:
        print(f"⚠️ 更新 .env 失败: {e}")
        return False


def prompt_and_set_env_key(key_name):
    value = getpass.getpass(f"请输入 {key_name} (输入不会显示): ").strip()
    if not value:
        print("❌ 未输入 Key")
        return False
    ok = set_env_key(key_name, value)
    if ok:
        print(f"✅ 已写入 {key_name} 到 {ENV_PATH}")
    return ok


def check_existing_key(key_name, provider_name=None):
    # 1) .env
    env_keys = read_env_keys()
    if key_name in env_keys and env_keys[key_name]:
        return True
    # 2) models.providers
    providers = get_models_providers()
    if provider_name and provider_name in providers:
        if providers.get(provider_name, {}).get("apiKey"):
            return True
    # 3) auth-profiles.json
    try:
        if os.path.exists(AUTH_PROFILES_PATH):
            with open(AUTH_PROFILES_PATH, "r") as f:
                data = json.load(f)
            profiles = data.get("profiles", {})
            for _, profile in profiles.items():
                if provider_name and profile.get("provider") != provider_name:
                    continue
                ptype = profile.get("type")
                if ptype in ["api_key", "token"]:
                    if profile.get("key") or profile.get("token"):
                        return True
    except Exception:
        pass
    return False


def choose_or_prompt_key(key_name, provider_name=None):
    exists = check_existing_key(key_name, provider_name)
    if not exists:
        return prompt_and_set_env_key(key_name)
    print(f"检测到已有 {key_name}")
    print("1. 使用已有 Key")
    print("2. 输入新 Key (计费隔离)")
    c = input("请选择 [1-2]: ").strip()
    if c == "2":
        return prompt_and_set_env_key(key_name)
    print("✅ 已继续使用已有 Key")
    return True


def clear_web_search_perplexity():
    run_cli(["config", "unset", "tools.web.search.perplexity"])


def set_web_search_provider(provider, base_url=None, model=None):
    run_cli(["config", "set", "tools.web.search.provider", provider])
    if base_url is not None:
        run_cli(["config", "set", "tools.web.search.perplexity.baseUrl", base_url])
    if model is not None:
        run_cli(["config", "set", "tools.web.search.perplexity.model", model])


def embeddings_config_menu():
    while True:
        show_header("向量化/记忆检索配置")
        ms = get_memory_search_config()
        provider = ms.get("provider", "auto")
        local_path = (ms.get("local") or {}).get("modelPath")
        remote = ms.get("remote") or {}
        remote_base = remote.get("baseUrl")

        print(f"当前模式: {provider}")
        if local_path:
            print(f"本地模型: {local_path}")
        if remote_base:
            print(f"自定义端点: {remote_base}")

        print("\n1. Auto (推荐，依赖 .env)")
        print("2. OpenAI")
        print("3. Gemini")
        print("4. Voyage")
        print("5. Local")
        print("6. Custom OpenAI-compatible")
        print("T. 输出 .env 模板")
        print("0. 返回")

        choice = input("\n请选择: ").strip().lower()
        if choice == "0":
            break
        elif choice == "t":
            ok = write_env_template(to_env=True)
            if ok:
                print(f"✅ 模板已写入: {ENV_PATH} (同时更新 {ENV_TEMPLATE_PATH})")
            pause()
        elif choice == "1":
            clear_memory_search_config(clear_provider=True)
            print("✅ 已设置为 Auto (依赖 .env)")
            print("⚠️ 建议重启服务后生效")
            pause()
        elif choice in ["2", "3", "4"]:
            provider_map = {"2": "openai", "3": "gemini", "4": "voyage"}
            key_map = {"2": "OPENAI_API_KEY", "3": "GEMINI_API_KEY", "4": "VOYAGE_API_KEY"}
            clear_memory_search_config(clear_provider=False)
            run_cli(["config", "set", "memorySearch.provider", provider_map[choice]])
            print(f"✅ 已设置 provider: {provider_map[choice]}")
            choose_or_prompt_key(key_map[choice], provider_map[choice])
            print("⚠️ 建议重启服务后生效")
            pause()
        elif choice == "5":
            path = input("请输入本地模型路径: ").strip()
            if not path:
                continue
            if not os.path.exists(path):
                print("❌ 路径不存在")
                pause()
                continue
            clear_memory_search_config(clear_provider=False)
            run_cli(["config", "set", "memorySearch.provider", "local"])
            run_cli(["config", "set", "memorySearch.local.modelPath", path])
            print("✅ 已设置为 Local 模式")
            print("⚠️ 建议重启服务后生效")
            pause()
        elif choice == "6":
            base_url = input("请输入自定义 OpenAI 兼容 Base URL: ").strip()
            if not base_url:
                continue
            clear_memory_search_config(clear_provider=False)
            run_cli(["config", "set", "memorySearch.provider", "openai"])
            run_cli(["config", "set", "memorySearch.remote.baseUrl", base_url])
            print("✅ 已设置自定义 OpenAI 兼容端点")
            print("⚠️ 请在 ~/.openclaw/.env 配置 OPENAI_API_KEY")
            print("⚠️ 建议重启服务后生效")
            pause()


def web_search_config_menu():
    while True:
        show_header("工具/搜索配置")
        cfg.load()
        search_cfg = cfg.data.get("tools", {}).get("web", {}).get("search", {})
        provider = search_cfg.get("provider", "brave")
        perplexity_cfg = search_cfg.get("perplexity", {})
        base_url = perplexity_cfg.get("baseUrl")
        model = perplexity_cfg.get("model")

        print(f"当前默认 provider: {provider}")
        if provider == "perplexity":
            if base_url:
                print(f"baseUrl: {base_url}")
            if model:
                print(f"model: {model}")

        print("\n1. 配置 Brave Search")
        print("2. 配置 Perplexity")
        print("3. 选择默认 provider (切换生效)")
        print("0. 返回")

        choice = input("\n请选择: ").strip().lower()
        if choice == "0":
            break
        elif choice == "1":
            clear_web_search_perplexity()
            set_web_search_provider("brave")
            choose_or_prompt_key("BRAVE_API_KEY", "brave")
            print("✅ 已切换默认 provider 为 Brave")
            print("⚠️ 建议重启服务后生效")
            pause()
        elif choice == "2":
            perplexity_submenu()
        elif choice == "3":
            select_default_search_provider()


def select_default_search_provider():
    while True:
        show_header("选择默认搜索 provider")
        print("1. Brave")
        print("2. Perplexity")
        print("0. 返回")
        c = input("\n请选择: ").strip().lower()
        if c == "0":
            break
        elif c == "1":
            set_web_search_provider("brave")
            print("✅ 默认 provider 已切换为 Brave")
            print("⚠️ 建议重启服务后生效")
            pause()
            break
        elif c == "2":
            set_web_search_provider("perplexity")
            print("✅ 默认 provider 已切换为 Perplexity")
            print("⚠️ 建议重启服务后生效")
            pause()
            break



def perplexity_submenu():
    while True:
        show_header("Perplexity 搜索配置")
        print("1. 官方 Perplexity API")
        print("2. OpenRouter (Perplexity Sonar)")
        print("0. 返回")
        choice = input("\n请选择: ").strip().lower()
        if choice == "0":
            break
        elif choice == "1":
            set_web_search_provider("perplexity", base_url="https://api.perplexity.ai", model="perplexity/sonar-pro")
            choose_or_prompt_key("PERPLEXITY_API_KEY", "perplexity")
            print("✅ 已设置为 Perplexity 官方")
            print("⚠️ 建议重启服务后生效")
            pause()
            break
        elif choice == "2":
            set_web_search_provider("perplexity", base_url="https://openrouter.ai/api/v1", model="perplexity/sonar-pro")
            choose_or_prompt_key("OPENROUTER_API_KEY", "openrouter")
            print("✅ 已设置为 OpenRouter (Perplexity Sonar)")
            print("⚠️ 建议重启服务后生效")
            pause()
            break


def delete_provider(provider_name):
    """删除服务商（彻底清理）：模型用 CLI 删除，auth-profiles 文件清理"""
    provider = normalize_provider_name(provider_name)
    cfg.load()
    models = cfg.get_models_by_provider().get(provider, [])
    profiles = cfg.get_profiles_by_provider().get(provider, [])

    show_header(f"删除服务商: {provider}")
    print("将删除以下内容：\n")
    print("┌─ 模型 ─────────────────────────────────────┐")
    if not models:
        print("│  (无模型)                                   │")
    for m in models:
        print(f"│  ✓ {m['_display_name']:<35}")
    print("└────────────────────────────────────────────┘")

    print("\n┌─ 账号 ─────────────────────────────────────┐")
    if not profiles:
        print("│  (无账号)                                   │")
    for p in profiles:
        display = p.get('email') or p.get('_key').split(':')[-1]
        mode = p.get('mode', 'token')
        mode_label = "OAuth" if mode == "oauth" else "API Key"
        print(f"│  {display:<25} ({mode_label})")
    print("└────────────────────────────────────────────┘")

    confirm = input("\n确认删除该服务商及以上内容？(y/n): ").strip().lower()
    if confirm != 'y':
        return

    # 1) 删除模型（CLI 优先）
    for m in models:
        model_key = m['_full_name']
        _, _, retcode = run_cli(["config", "unset", f'agents.defaults.models["{model_key}"]'])
        if retcode != 0:
            # CLI 失败则回退到文件级删除（保底）
            try:
                with open(CONFIG_PATH, 'r') as f:
                    data = json.load(f)
                models_map = data.get("agents", {}).get("defaults", {}).get("models", {})
                if model_key in models_map:
                    del models_map[model_key]
                    backup_config()
                    with open(CONFIG_PATH, 'w') as f:
                        json.dump(data, f, indent=2)
            except Exception:
                pass

    # 1.1) 清理 models.providers 中的自定义 provider
    providers = get_models_providers()
    if provider in providers:
        del providers[provider]
        set_models_providers(providers)

    # 2) 清理 auth-profiles（文件级）
    if os.path.exists(AUTH_PROFILES_PATH):
        try:
            with open(AUTH_PROFILES_PATH, 'r') as f:
                data = json.load(f)
            profiles_map = data.get("profiles", {})
            to_delete = [k for k, v in profiles_map.items() if v.get("provider") == provider]
            for k in to_delete:
                del profiles_map[k]
            backup_config()
            with open(AUTH_PROFILES_PATH, 'w') as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            print(f"⚠️ 清理 auth profiles 失败: {e}")

    # 3) 清理 openclaw.json 里的 auth.profiles
    try:
        with open(CONFIG_PATH, 'r') as f:
            data = json.load(f)
        auth_profiles = data.get("auth", {}).get("profiles", {})
        to_delete = [k for k, v in auth_profiles.items() if v.get("provider") == provider]
        for k in to_delete:
            del auth_profiles[k]
        if to_delete:
            backup_config()
            with open(CONFIG_PATH, 'w') as f:
                json.dump(data, f, indent=2)
    except Exception as e:
        print(f"⚠️ 清理 openclaw.json auth profiles 失败: {e}")

    cfg.load()
    print("\n✅ 删除完成。建议重启服务后生效。")
    pause()

def fetch_openai_models(base_url, api_key):
    """尝试从 OpenAI 兼容 /models 拉取模型列表"""
    try:
        import urllib.request
        import urllib.error
        url = base_url.rstrip('/') + '/models'
        req = urllib.request.Request(url)
        if api_key:
            req.add_header('Authorization', f'Bearer {api_key}')
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read().decode('utf-8')
        data = json.loads(body)
        models = data.get('data', []) if isinstance(data, dict) else []
        result = []
        for m in models:
            mid = m.get('id') if isinstance(m, dict) else None
            if mid:
                result.append({'id': mid, 'name': mid})
        return result
    except Exception:
        return []


def add_custom_provider():
    show_header("添加自定义服务商")
    print("💡 适用于自建 API 或未在官方列表中的服务商")
    provider = normalize_provider_name(input("\n请输入服务商名称 (如 my-local-llm): "))
    if not provider:
        return

    show_header("自定义服务商配置")
    print("选择兼容方式：")
    print("1. OpenAI (openai-completions)")
    print("2. Anthropic (anthropic-messages)")
    api_choice = input("\n请选择 [1-2]: ").strip()
    api = "openai-completions" if api_choice == "1" else "anthropic-messages"

    base_url = input("\n请输入 Base URL: ").strip()
    api_key = input("请输入 API Key: ").strip()

    # 写入 models.providers
    providers = get_models_providers()
    providers[provider] = {
        "baseUrl": base_url,
        "apiKey": api_key,
        "api": api,
        "models": providers.get(provider, {}).get("models", [])
    }
    set_models_providers(providers)

    # 若 OpenAI 兼容，尝试拉取 /models
    models = []
    if api == "openai-completions":
        print("\n⏳ 尝试从 /models 拉取模型列表...")
        models = fetch_openai_models(base_url, api_key)

    if models:
        print(f"\n获取到 {len(models)} 个模型")
        # 简单分页展示
        page_size = 15
        page = 0
        while True:
            show_header(f"选择模型 ({provider})")
            start = page * page_size
            end = min(start + page_size, len(models))
            for i, m in enumerate(models[start:end]):
                idx = start + i + 1
                print(f"{idx:>3}. {m['name']}")
            print("\n[N] 下一页  [P] 上一页  [M] 手动输入  [0] 取消")
            choice = input("\n请选择模型编号: ").lower()
            if choice == "0":
                break
            elif choice == "n" and end < len(models):
                page += 1
            elif choice == "p" and page > 0:
                page -= 1
            elif choice == "m":
                break
            elif choice.isdigit():
                idx = int(choice) - 1
                if 0 <= idx < len(models):
                    add_custom_model(provider, models[idx]['id'], models[idx]['name'])
                    break
    else:
        print("\n未获取到模型列表，进入手动输入模式")
        add_custom_model(provider, None, None)

    manage_provider(provider)

def manage_provider(provider_name):
    while True:
        cfg.load()
        sanitize_quoted_model_keys()
        show_header(f"管理服务商: {provider_name}")
        profiles = cfg.get_profiles_by_provider().get(provider_name, [])
        
        print("┌─ 账号池 ─────────────────────────────────┐")
        has_any = False
        if not profiles:
            pass
        for i, p in enumerate(profiles):
            display = p.get('email') or p.get('_key').split(':')[-1]
            mode = p.get('mode', 'token')
            mode_label = "OAuth" if mode == "oauth" else "API Key"
            print(f"│  [{i+1}] {display:<25} ({mode_label})")
            has_any = True
        # 自定义 provider 的配置型账号展示
        providers_cfg = get_models_providers()
        if provider_name in providers_cfg:
            entry = providers_cfg.get(provider_name, {})
            if entry.get("apiKey"):
                print(f"│  [C] 配置型账号 (models.providers)         │")
                has_any = True
        if not has_any:
            print("│  (无可用账号)                              │")
        print("└───────────────────────────────────────────┘")
        
        print("\n┌─ 已激活模型 ─────────────────────────────┐")
        models = cfg.get_models_by_provider().get(provider_name, [])
        if not models:
            print("│  (未激活任何模型)                          │")
        for m in models:
            print(f"│  ✓ {m['_display_name']:<35}")
        print("└───────────────────────────────────────────┘")

        print("\n[A] 绑定新账号 (API Key / OAuth)")
        print("[M] 激活模型")
        if provider_name in get_models_providers():
            print("[R] 拉取模型列表 (/models)")
        print("[D] 删除服务商 (彻底清理)")
        print("[0] 返回")
        choice = input("\n请选择: ").lower()
        
        if choice == "0": break
        elif choice == "a":
            add_account_for_provider(provider_name)
        elif choice == "m":
            add_model_to_provider(provider_name)
        elif choice == "r":
            refresh_custom_provider_models(provider_name)
        elif choice == "d":
            delete_provider(provider_name)

def add_account_for_provider(provider_name):
    """为指定服务商添加账号，使用正确的 CLI 流程"""
    show_header(f"为 {provider_name} 绑定账号")
    
    # 检查是否有专用的 API Key 添加方式
    auth_choice = API_KEY_PROVIDERS.get(provider_name)
    
    # 已知的 OAuth 服务商
    oauth_providers = ["google-antigravity", "github-copilot"]
    
    if provider_name in oauth_providers:
        # OAuth 登录流程
        print(f"💡 {provider_name} 使用 OAuth 认证")
        print(f"\n即将启动 OAuth 登录流程...\n")
        run_command([OPENCLAW_BIN, "models", "auth", "login", "--provider", provider_name], capture=False)
    elif auth_choice:
        # API Key 流程 - 使用 paste-token 并指定 provider
        print(f"💡 {provider_name} 使用 API Key 认证")
        print(f"\n即将启动 API Key 输入流程...")
        print(f"   命令: openclaw models auth paste-token --provider {provider_name}\n")
        run_command([OPENCLAW_BIN, "models", "auth", "paste-token", "--provider", provider_name], capture=False)
    else:
        # 未知类型，让用户选择
        print(f"请选择 {provider_name} 的认证方式：\n")
        print("1. API Key (粘贴密钥)")
        print("2. OAuth (浏览器登录)")
        print("3. 通用 Token")
        
        choice = input("\n请选择 [1-3]: ")
        if choice == "1":
            run_command([OPENCLAW_BIN, "models", "auth", "paste-token", "--provider", provider_name], capture=False)
        elif choice == "2":
            run_command([OPENCLAW_BIN, "models", "auth", "login", "--provider", provider_name], capture=False)
        elif choice == "3":
            # 通用 Token 也显式绑定 provider，避免落到已有账号
            run_command([OPENCLAW_BIN, "models", "auth", "paste-token", "--provider", provider_name], capture=False)
    
    # 🛡️ 清理无效 token (防止 CLI 取消操作产生的垃圾数据)
    cleaned = sanitize_auth_profiles(provider_name)
    if cleaned:
        print(f"\n🧹 已自动清理无效的认证条目: {', '.join(cleaned)}")
        print("   (可能是因为输入被取消或中断)")
    else:
        print("\n✅ 认证流程已完成")
    
    print("\n⚠️ 账号变更可能需要重启服务后生效")
    pause()

def refresh_custom_provider_models(provider):
    """拉取 /models 并可选择添加"""
    providers = get_models_providers()
    entry = providers.get(provider, {})
    api = entry.get("api")
    base_url = entry.get("baseUrl")
    api_key = entry.get("apiKey")

    if api != "openai-completions":
        print("\n当前仅支持 OpenAI 兼容 /models 拉取")
        pause()
        return
    if not base_url:
        print("\n未配置 baseUrl")
        pause()
        return

    print("\n⏳ 正在拉取 /models ...")
    models = fetch_openai_models(base_url, api_key)
    if not models:
        print("\n未获取到模型列表")
        pause()
        return

    page_size = 15
    page = 0
    while True:
        show_header(f"选择模型 ({provider})")
        start = page * page_size
        end = min(start + page_size, len(models))
        for i, m in enumerate(models[start:end]):
            idx = start + i + 1
            print(f"{idx:>3}. {m['name']}")
        print("\n[N] 下一页  [P] 上一页  [M] 手动输入  [0] 取消")
        choice = input("\n请选择模型编号: ").lower()
        if choice == "0":
            break
        elif choice == "n" and end < len(models):
            page += 1
        elif choice == "p" and page > 0:
            page -= 1
        elif choice == "m":
            add_custom_model(provider, None, None)
            break
        elif choice.isdigit():
            idx = int(choice) - 1
            if 0 <= idx < len(models):
                add_custom_model(provider, models[idx]['id'], models[idx]['name'])
                break


def add_custom_model(provider, model_id=None, model_name=None):
    """向自定义 provider 添加模型，并激活到 allowlist"""
    if not model_id:
        model_id = input("请输入模型 ID: ").strip()
        if not model_id:
            return
    if not model_name:
        model_name = input("请输入模型显示名 (留空同 ID): ").strip() or model_id

    providers = get_models_providers()
    entry = providers.get(provider, {})
    models = entry.get("models", [])
    models.append({"id": model_id, "name": model_name})
    entry["models"] = models
    providers[provider] = entry
    set_models_providers(providers)

    # 激活 allowlist
    full_key = f"{provider}/{model_id}"
    set_model_config(full_key, {})


def add_model_to_provider(provider, is_custom=False):
    show_header(f"在 {provider} 下管理模型")
    
    # 获取当前已激活的模型
    cfg.load()
    activated_models = set(cfg.data.get("agents", {}).get("defaults", {}).get("models", {}).keys())
    
    # 自定义 provider：直接走自定义模型添加
    providers = get_models_providers()
    if provider in providers:
        print("\n该服务商为自定义 provider，进入模型定义流程")
        add_custom_model(provider)
        return

    # 尝试从 CLI 获取可选模型
    if not is_custom:
        print("⏳ 正在获取可用模型列表...\n")
        available_models = fetch_models_for_provider(provider)
        
        if available_models:
            print(f"找到 {len(available_models)} 个可用模型")
            print("✅ = 已激活  ⬜ = 未激活\n")
            
            # 分页显示
            page_size = 15
            page = 0
            
            while True:
                show_header(f"在 {provider} 下管理模型")
                print(f"✅ = 已激活  ⬜ = 未激活  (第 {page+1} 页)\n")
                
                start = page * page_size
                end = min(start + page_size, len(available_models))
                
                for i, m in enumerate(available_models[start:end]):
                    model_key = m['key']
                    is_activated = "✅" if model_key in activated_models else "⬜"
                    global_idx = start + i + 1
                    print(f"{global_idx:>3}. {is_activated} {m['name']:<32} ({model_key.split('/')[-1]})")
                
                print(f"\n--- 共 {len(available_models)} 个模型 ---")
                print("[N] 下一页  [P] 上一页  [A] 全部激活  [M] 手动输入  [0] 返回")
                
                choice = input("\n请输入模型编号 (支持全局序号) / N下一页 / P上一页: ").lower()
                
                if choice == "0": 
                    return
                elif choice == "n" and end < len(available_models):
                    page += 1
                elif choice == "p" and page > 0:
                    page -= 1
                elif choice == "a":
                    # 全部激活当前页
                    confirm = input(f"确定要激活当前页 {end-start} 个模型吗？(y/n): ")
                    if confirm.lower() == 'y':
                        for m in available_models[start:end]:
                            if m['key'] not in activated_models:
                                activate_model_silent(m['key'])
                                activated_models.add(m['key'])
                        print(f"✅ 已激活 {end-start} 个模型")
                        pause()
                elif choice == "m":
                    break  # 跳到手动输入
                elif choice.isdigit():
                    idx = int(choice) - 1
                    if 0 <= idx < len(available_models):
                        model_key = available_models[idx]['key']
                        if model_key in activated_models:
                            # 取消激活
                            confirm = input(f"模型 {model_key} 已激活，要取消激活吗？(y/n): ")
                            if confirm.lower() == 'y':
                                deactivate_model(model_key)
                                activated_models.discard(model_key)
                        else:
                            # 激活
                            activate_model(model_key)
                            activated_models.add(model_key)
                        # 刷新显示
                        cfg.load()
                        activated_models = set(cfg.data.get("agents", {}).get("defaults", {}).get("models", {}).keys())
            
            # 如果选择了手动输入，继续下面的逻辑
    
    # 手动输入模式
    print("\n--- 手动输入模式 ---")
    name = input("请输入模型标识 (如 gpt-4o): ").strip()
    if not name: return
    
    # 构建完整的模型键名
    full_key = f"{provider}/{name}" if "/" not in name else name
    
    url = input("请输入 Base URL (留空使用默认): ").strip()
    activate_model(full_key, url)

def activate_model_silent(model_key, base_url=None):
    """静默激活模型（不显示提示）- 使用 CLI"""
    config = {}
    if base_url:
        config["baseUrl"] = base_url
    return set_model_config(model_key, config)

def deactivate_model(model_key):
    """取消激活模型 - 使用 CLI"""
    # 使用 config unset 删除模型
    _, stderr, retcode = run_cli(["config", "unset", f'agents.defaults.models["{model_key}"]'])
    if retcode == 0:
        print(f"\n✅ 模型 {model_key} 已取消激活")
    else:
        print(f"\n❌ 取消激活失败: {stderr}")
    pause()

def activate_model(model_key, base_url=None):
    """激活模型到配置中 - 使用 CLI"""
    config = {}
    if base_url:
        config["baseUrl"] = base_url
    ok = set_model_config(model_key, config)
    
    if ok:
        print(f"\n✅ 模型 {model_key} 已激活！")
    else:
        print(f"\n❌ 激活失败")
    pause()

# --- 模块二：资产大盘 (Health) ---
def assets_dashboard():
    cfg.load()
    show_header("📊 资产大盘 (Health)")
    print("⏳ 正在获取实时状态...\n")
    
    # 获取完整状态（使用 --usage 参数获取完整用量）
    usage_output, _, usage_code = run_command([OPENCLAW_BIN, "status", "--usage"])
    status = fetch_model_status()
    
    # 1. 账号 Token 有效期 (OAuth 登录状态)
    print("┌─ 🔑 账号 Token 状态 ────────────────────────────────┐")
    oauth_data = status.get("auth", {}).get("oauth", {}).get("profiles", [])
    
    if not oauth_data:
        print("│  (尚未绑定任何 OAuth 账号)                          │")
    else:
        for p in oauth_data:
            provider = p.get("provider", "unknown")
            label = p.get("label", "").split("(")[-1].rstrip(")")
            remaining_ms = p.get("remainingMs", 0)
            
            if remaining_ms > 86400000:
                time_str = f"{remaining_ms // 86400000}天"
                status_icon = "🟢"
            elif remaining_ms > 3600000:
                time_str = f"{remaining_ms // 3600000}小时"
                status_icon = "🟡"
            elif remaining_ms > 0:
                time_str = f"{remaining_ms // 60000}分钟"
                status_icon = "🔴"
            else:
                time_str = "已过期"
                status_icon = "⛔"
            
            print(f"│ {status_icon} {provider:<18} | {label:<12} | Token: {time_str}")
    print("└─────────────────────────────────────────────────────┘")
    print("   💡 Token 有效期指 OAuth 登录状态，非模型用量配额")
    
    # 2. 模型资产概览
    default_model = status.get("defaultModel", "")
    allowed_models = status.get("allowed", [])
    
    print("\n┌─ 🤖 已激活模型 ──────────────────────────────────────┐")
    if not allowed_models:
        print("│  (尚未激活任何模型)                                  │")
    else:
        for m in allowed_models:
            is_default = "⭐" if m == default_model else "  "
            if "/" in m:
                provider, name = m.split("/", 1)
            else:
                provider, name = "其他", m
            print(f"│ {is_default} {name:<45}")
    print("└──────────────────────────────────────────────────────┘")
    
    # 3. 路由摘要
    print(f"\n📍 默认模型: {default_model or '未设置'}")
    fallbacks = status.get("fallbacks", [])
    if fallbacks:
        print(f"🔄 备选链: {' → '.join(fallbacks[:3])}")
    
    # 4. 子 Agent 状态
    sub_status = cfg.get_subagent_status()
    sub_str = "✅ 开启" if sub_status["enabled"] else "❌ 关闭"
    print(f"👥 子 Agent: {sub_str} (并发上限: {sub_status['maxConcurrent']})")
    
    # 5. 完整用量统计 (使用 openclaw status --usage)
    print("\n" + "=" * 55)
    print(" 📈 模型用量配额 (完整列表) ".center(55, "="))
    print("=" * 55)
    
    if usage_code == 0 and usage_output:
        # 提取用量统计部分
        in_usage_section = False
        usage_lines = []
        for line in usage_output.split("\n"):
            if "用量统计" in line or "Usage:" in line:
                in_usage_section = True
                continue
            if in_usage_section:
                # 遇到空行或新的标题则结束
                if line.strip() == "" and usage_lines:
                    break
                if line.startswith("FAQ:") or line.startswith("Troubleshooting:"):
                    break
                if line.strip():
                    usage_lines.append(line)
        
        if usage_lines:
            for line in usage_lines:
                print(line)
        else:
            print("  (未获取到用量信息)")
        print()
        
        # 提供查看完整输出的选项
        print("[F] 查看完整状态输出  [C] 查看用量成本统计  [Enter] 返回")
        choice = input().lower()
        if choice == "f":
            show_header("📈 完整状态输出")
            print(usage_output)
            pause()
        elif choice == "c":
            show_usage_cost()
    else:
        print("  (无法获取用量信息)")
        pause()

def show_usage_cost():
    """显示用量成本统计"""
    show_header("💰 用量成本统计")
    print("⏳ 正在获取最近 7 天的用量成本...\n")
    
    stdout, _, code = run_command([OPENCLAW_BIN, "gateway", "usage-cost", "--days", "7"])
    if code == 0:
        print(stdout)
    else:
        print("❌ 无法获取用量成本")
    
    print("\n[D] 查看每日明细  [Enter] 返回")
    choice = input().lower()
    if choice == "d":
        stdout_json, _, _ = run_command([OPENCLAW_BIN, "gateway", "usage-cost", "--days", "7", "--json"])
        try:
            data = json.loads(stdout_json)
            print("\n📅 每日明细:")
            print("-" * 50)
            for day in data.get("daily", []):
                date = day.get("date", "")
                cost = day.get("totalCost", 0)
                tokens = day.get("totalTokens", 0)
                print(f"  {date}: ${cost:.2f} · {tokens/1000:.1f}k tokens")
            print("-" * 50)
        except:
            print("无法解析数据")
        pause()
    else:
        pause()

# --- 模块三：任务指派 (Routing) ---
def agent_routing():
    while True:
        cfg.load()
        show_header("🤖 任务指派 (Routing)")
        
        # 显示全局默认
        global_model = cfg.data.get("agents", {}).get("defaults", {}).get("model", {})
        if isinstance(global_model, dict):
            global_primary = global_model.get("primary", "未设置")
            global_fallbacks = global_model.get("fallbacks", [])
        else:
            global_primary = global_model or "未设置"
            global_fallbacks = []
        
        print(f"📍 全局默认: {global_primary}")
        if global_fallbacks:
            print(f"   备选链: {' → '.join(global_fallbacks[:2])}")
        print("   💡 说明：OpenClaw 先在同一 provider 内轮换账号；若该 provider 全部账号冷却/不可用，才会切到下一个模型。")
        print()
        
        print("[D] 设置全局默认模型")
        print("[G] 子 Agent 策略 (权限/并发)")
        print("-" * 50)
        
        agents = cfg.data.get("agents", {}).get("list", [])
        if not agents:
            print("未发现任何已配置的 Agent。")
        else:
            print(f"{'ID':<15} | {'主要模型':<30}")
            print("-" * 50)
            for i, a in enumerate(agents):
                m = a.get("model", "跟随全局")
                if isinstance(m, dict):
                    m_display = m.get("primary", "跟随全局")
                else:
                    m_display = m or "跟随全局"
                print(f"{i+1}. {a.get('id'):<12} | {m_display:<30}")
        
        print("\n[0] 返回主菜单")
        choice = input("\n请选择: ").lower()
        
        if choice == "0": break
        elif choice == "d":
            set_global_default_model()
        elif choice == "g":
            subagent_settings()
        elif choice.isdigit():
            idx = int(choice) - 1
            if 0 <= idx < len(agents):
                configure_agent(agents[idx], agent_index=idx)

def set_global_default_model():
    """设置全局默认模型和备选链"""
    while True:
        cfg.load()
        show_header("📍 全局默认模型设置")
        
        global_model = cfg.data.get("agents", {}).get("defaults", {}).get("model", {})
        if isinstance(global_model, dict):
            primary = global_model.get("primary", "未设置")
            fallbacks = global_model.get("fallbacks", [])
        else:
            primary = global_model or "未设置"
            fallbacks = []
        
        print(f"1. 🌟 首选模型: {primary}")
        print(f"2. 🔄 备选模型: {fallbacks[0] if len(fallbacks) > 0 else '未设置'}")
        print(f"3. 🔄 第二备选: {fallbacks[1] if len(fallbacks) > 1 else '未设置'}")
        print("\n[0] 返回")
        
        choice = input("\n请选择修改项 [1-3]: ")
        if choice == "0": break
        elif choice in ["1", "2", "3"]:
            new_model = select_model_from_inventory()
            if new_model:
                success = False
                if choice == "1":
                    # 使用 CLI 设置默认模型 (热生效)
                    stdout, stderr, retcode = run_cli(["models", "set", new_model])
                    if retcode == 0:
                        print(f"\n✅ 已设置首选模型: {new_model}")
                        success = True
                    else:
                        # fallback: 用 config set
                        stdout, stderr, retcode = run_cli(["config", "set", "agents.defaults.model.primary", new_model])
                        if retcode == 0:
                            print(f"\n✅ 已设置首选模型: {new_model}")
                            success = True
                elif choice in ["2", "3"]:
                    # 备选模型需要构建 fallbacks 数组
                    cfg.load()
                    global_model = cfg.data.get("agents", {}).get("defaults", {}).get("model", {})
                    if isinstance(global_model, dict):
                        fallbacks = global_model.get("fallbacks", [])
                    else:
                        fallbacks = []
                    
                    idx = int(choice) - 2  # choice 2 -> idx 0, choice 3 -> idx 1
                    while len(fallbacks) <= idx:
                        fallbacks.append("")
                    fallbacks[idx] = new_model
                    
                    # 用 CLI 设置 (需要 JSON 格式)
                    fallbacks_json = json.dumps(fallbacks)
                    stdout, stderr, retcode = run_cli(["config", "set", "agents.defaults.model.fallbacks", fallbacks_json, "--json"])
                    if retcode == 0:
                        label = "备选模型" if choice == "2" else "第二备选"
                        print(f"\n✅ 已设置{label}: {new_model}")
                        success = True
                
                if not success:
                    print(f"\n❌ 设置失败")
                pause()

def subagent_settings():
    while True:
        cfg.load()
        status = cfg.get_subagent_status()
        show_header("👥 子 Agent 全局策略")
        
        enabled_str = "✅ 已启用" if status["enabled"] else "❌ 已禁用"
        allow_str = ", ".join(status["allowAgents"]) if status["allowAgents"] else "无 (禁用状态)"
        
        print(f"1. 开关状态: {enabled_str}")
        print(f"2. 最大并发: {status['maxConcurrent']}")
        print(f"3. 白名单: {allow_str}")
        print("\n[0] 返回")
        
        choice = input("\n请选择修改项: ")
        if choice == "0": break
        elif choice == "1":
            if status["enabled"]:
                cfg.update_subagent_global(allow_agents=[])
                print("✅ 已禁用子 Agent")
            else:
                cfg.update_subagent_global(allow_agents=["*"])
                print("✅ 已启用子 Agent (允许所有)")
            print("⚠️ 需要重启服务后生效")
            pause()
        elif choice == "2":
            num = input("请输入新的最大并发数 [1-10]: ")
            if num.isdigit() and 1 <= int(num) <= 10:
                cfg.update_subagent_global(max_concurrent=int(num))
                print(f"✅ 已设置为 {num}")
                print("⚠️ 需要重启服务后生效")
            pause()
        elif choice == "3":
            print("\n- 输入 '*' 允许所有 agent")
            print("- 输入具体 agent ID，用逗号分隔 (如: worker1,worker2)")
            print("- 输入空白清空白名单 (禁用)")
            raw = input("\n请输入白名单: ").strip()
            if raw == "": 
                allow_list = []
            elif raw == "*": 
                allow_list = ["*"]
            else: 
                allow_list = [x.strip() for x in raw.split(",") if x.strip()]
            cfg.update_subagent_global(allow_agents=allow_list)
            print(f"✅ 白名单已更新为: {allow_list}")
            print("⚠️ 需要重启服务后生效")
            pause()

def configure_agent(agent, agent_index=0):
    """配置单个 Agent - 使用 CLI"""
    while True:
        cfg.load()
        agent = cfg.data.get("agents", {}).get("list", [])[agent_index] if agent_index < len(cfg.data.get("agents", {}).get("list", [])) else agent
        show_header(f"配置 Agent: {agent.get('id')}")
        m = agent.get("model", {})
        primary = m.get("primary") if isinstance(m, dict) else m
        fallbacks = m.get("fallbacks", []) if isinstance(m, dict) else []

        print(f"1. 🌟 主模型: {primary or '跟随全局'}")
        print(f"2. 🔄 第一备选: {fallbacks[0] if len(fallbacks) > 0 else '无'}")
        print(f"3. 🔄 第二备选: {fallbacks[1] if len(fallbacks) > 1 else '无'}")
        print("\n[0] 返回")
        
        choice = input("\n请选择修改项: ")
        if choice == "0":
            break
        
        new_model = select_model_from_inventory()
        if new_model:
            # 使用 CLI 更新配置
            base_path = f"agents.list[{agent_index}].model"
            
            if choice == "1":
                _, _, retcode = run_cli(["config", "set", f"{base_path}.primary", new_model])
                if retcode == 0:
                    print(f"\n✅ 主模型已设置为: {new_model}")
                    agent["model"] = agent.get("model", {})
                    if not isinstance(agent["model"], dict):
                        agent["model"] = {"primary": agent["model"]}
                    agent["model"]["primary"] = new_model
            elif choice in ["2", "3"]:
                # 获取当前 fallbacks
                cfg.load()
                current_agent = cfg.data.get("agents", {}).get("list", [])[agent_index] if agent_index < len(cfg.data.get("agents", {}).get("list", [])) else {}
                current_model = current_agent.get("model", {})
                fallbacks = current_model.get("fallbacks", []) if isinstance(current_model, dict) else []
                
                idx = int(choice) - 2
                while len(fallbacks) <= idx:
                    fallbacks.append("")
                fallbacks[idx] = new_model
                
                fallbacks_json = json.dumps(fallbacks)
                _, _, retcode = run_cli(["config", "set", f"{base_path}.fallbacks", fallbacks_json, "--json"])
                if retcode == 0:
                    label = "备选模型" if choice == "2" else "第二备选"
                    print(f"\n✅ {label}已设置为: {new_model}")
                    # 更新当前显示缓存
                    agent["model"] = agent.get("model", {}) if isinstance(agent.get("model", {}), dict) else {"primary": agent.get("model")}
                    agent["model"]["fallbacks"] = fallbacks
            
            print("⚠️ 需要重启服务后生效")
            pause()

def select_model_from_inventory():
    cfg.load()
    all_models = cfg.get_all_models_flat()
    
    show_header("从资源库选择模型")
    if not all_models:
        print("(资源库中无可用模型，请先在「资源库」中激活模型)")
        pause()
        return None
    
    for i, m in enumerate(all_models):
        print(f"{i+1}. {m['display']}")
    
    c = input(f"\n请选择 [1-{len(all_models)} / Cancel]: ")
    if c.isdigit():
        idx = int(c) - 1
        if 0 <= idx < len(all_models):
            return all_models[idx]['full_name']
    return None

# --- 模块四：系统辅助 ---
def restart_gateway():
    """直接调用 CLI 命令，显示完整输出"""
    show_header("🔄 重启/重载服务")
    
    print("选择操作：\n")
    print("1. openclaw gateway restart")
    print("   (宿主机模式重启，需要 systemd)")
    print()
    print("3. 重启整个容器 (需要在宿主机操作)")
    print("   docker restart <容器名>")
    print("   (Docker 环境请在宿主机执行) ")
    print()
    print("[0] 取消")
    
    choice = input("\n请选择 [0-3]: ")
    
    if choice == "1":
        print("\n执行: openclaw gateway restart\n")
        print("-" * 40)
        run_command([OPENCLAW_BIN, "gateway", "restart"], capture=False)
        print("-" * 40)
        pause()
    elif choice == "3":
        print("\n⚠️ 容器重启需要在宿主机执行：")
        print()
        print("   docker restart <你的容器名>")
        print()
        print("   或通过 1Panel 面板操作")
        pause()

def system_utilities():
    while True:
        show_header("🛠️ 系统辅助")
        print("1. 🔄 重启/重载配置")
        print("2. 🚀 检查系统更新")
        print("3. 🛡️ 配置回滚")
        print("4. 🧙 重新运行 Onboard 向导")
        print("0. 返回")
        
        choice = input("\n请选择: ")
        if choice == "0": break
        elif choice == "1":
            restart_gateway()
        elif choice == "2":
            stdout, _, _ = run_command([OPENCLAW_BIN, "update", "status"])
            print(stdout); pause()
        elif choice == "3":
            rollback_config()
        elif choice == "4":
            run_onboard()

def run_onboard():
    """运行 OpenClaw Onboard 向导"""
    show_header("🧙 Onboard 向导")
    print("即将启动 OpenClaw 初始化向导...")
    print("\n💡 Onboard 可以帮助你：")
    print("   - 配置新的 API Key / OAuth 账号")
    print("   - 设置默认模型")
    print("   - 配置 Telegram 等渠道")
    print("   - 安装常用 Skills")
    print("\n⚠️ 注意：Onboard 会进入交互式流程，按 Ctrl+C 可随时退出\n")
    
    confirm = input("确定要启动吗？ (y/n): ")
    if confirm.lower() == 'y':
        run_command([OPENCLAW_BIN, "onboard"], capture=False)
        print("\n⚠️ 配置变更需要重启服务后生效")
    pause()

def rollback_config():
    show_header("配置回滚")
    if not os.path.exists(BACKUP_DIR):
        print("没有发现备份。"); pause(); return
    backups = sorted(os.listdir(BACKUP_DIR), reverse=True)[:10]
    for i, b in enumerate(backups):
        print(f"{i+1}. {b}")
    c = input("\n请选择要恢复的编号 [1-10]: ")
    if c.isdigit():
        idx = int(c)-1
        if 0 <= idx < len(backups):
            target = os.path.join(BACKUP_DIR, backups[idx])
            run_command(["cp", target, CONFIG_PATH])
            print("✅ 已恢复，请重启服务。"); pause()

# --- 模块五：网关设置 ---
def gateway_settings():
    while True:
        show_header("🌐 网关设置 (Gateway)")
        
        # 获取当前配置
        stdout, _, code = run_command([OPENCLAW_BIN, "config", "get", "gateway"])
        if code == 0:
            try:
                gw = json.loads(stdout)
            except:
                gw = {}
        else:
            gw = {}
        
        port = gw.get("port", 18789)
        bind_mode = gw.get("bind", "loopback")
        auth_mode = gw.get("auth", {}).get("mode", "token")
        trusted = gw.get("trustedProxies", [])
        ui_enabled = gw.get("controlUi", {}).get("enabled", False)
        
        print("┌─ 当前配置 ─────────────────────────────────────┐")
        print(f"│ 1. 端口 (port): {port}")
        print(f"│ 2. 绑定模式 (bind): {bind_mode}")
        print(f"│ 3. 认证模式 (auth): {auth_mode}")
        print(f"│ 4. 信任代理 (trustedProxies): {trusted}")
        print(f"│ 5. WebUI 开关: {'✅ 开启' if ui_enabled else '❌ 关闭'}")
        print("└────────────────────────────────────────────────┘")
        
        print("\n📖 配置说明:")
        print("   • port: Gateway 监听端口")
        print("   • bind: loopback(仅本机) | lan(局域网) | tailnet | auto")
        print("   • auth: token(令牌) | password(密码)")
        print("   • trustedProxies: 反代服务器IP，信任其 X-Forwarded-For")
        print("   • WebUI: 控制面板开关")
        
        print("\n[0] 返回")
        choice = input("\n请选择要修改的项 [1-5]: ")
        
        if choice == "0": break
        elif choice == "1":
            set_gateway_port()
        elif choice == "2":
            set_gateway_bind()
        elif choice == "3":
            set_gateway_auth()
        elif choice == "4":
            set_trusted_proxies()
        elif choice == "5":
            set_webui_toggle()

def set_gateway_port():
    show_header("设置网关端口")
    print("当前使用 CLI: openclaw config set gateway.port <值>\n")
    new_port = input("请输入新端口 (1024-65535): ").strip()
    if new_port.isdigit() and 1024 <= int(new_port) <= 65535:
        out, err, code = run_cli(["config", "set", "gateway.port", new_port])
        if code == 0:
            print(f"\n✅ 端口已设置为 {new_port}")
        else:
            print(f"\n❌ 设置失败: {err}")
        print("⚠️ 需要重启服务后生效")
    else:
        print("❌ 无效端口")
    pause()

def set_gateway_bind():
    show_header("设置绑定模式")
    print("当前使用 CLI: openclaw config set gateway.bind <值>\n")
    print("可选值:")
    print("  1. loopback - 仅本机访问 (127.0.0.1)")
    print("  2. lan      - 局域网访问 (0.0.0.0)")
    print("  3. tailnet  - Tailscale 网络")
    print("  4. auto     - 自动选择")
    
    choice = input("\n请选择 [1-4]: ")
    modes = {"1": "loopback", "2": "lan", "3": "tailnet", "4": "auto"}
    if choice in modes:
        out, err, code = run_cli(["config", "set", "gateway.bind", modes[choice]])
        if code == 0:
            print(f"\n✅ 绑定模式已设置为 {modes[choice]}")
        else:
            print(f"\n❌ 设置失败: {err}")
        print("⚠️ 需要重启服务后生效")
    pause()

def set_gateway_auth():
    show_header("设置认证模式")
    print("当前使用 CLI: openclaw config set gateway.auth.mode <值>\n")
    print("可选值:")
    print("  1. token    - 使用令牌认证 (推荐)")
    print("  2. password - 使用密码认证")
    
    choice = input("\n请选择 [1-2]: ")
    modes = {"1": "token", "2": "password"}
    if choice in modes:
        out, err, code = run_cli(["config", "set", "gateway.auth.mode", modes[choice]])
        if code == 0:
            print(f"\n✅ 认证模式已设置为 {modes[choice]}")
            if choice == "2":
                pwd = input("请输入新密码: ").strip()
                if pwd:
                    run_cli(["config", "set", "gateway.auth.password", pwd])
        else:
            print(f"\n❌ 设置失败: {err}")
        print("⚠️ 需要重启服务后生效")
    pause()

def set_trusted_proxies():
    show_header("设置信任代理 IP")
    print("当前使用 CLI: openclaw config set gateway.trustedProxies '[...]' --json\n")
    print("💡 说明: 当使用 Nginx/Caddy 反代时，需要将反代服务器 IP 加入信任列表")
    print("   这样 OpenClaw 才会信任 X-Forwarded-For 头中的真实客户端 IP\n")
    
    # 获取当前值
    stdout, _, _ = run_cli(["config", "get", "gateway.trustedProxies"])
    print(f"当前值: {stdout}\n")
    
    print("操作:")
    print("  1. 添加 IP")
    print("  2. 清空列表")
    print("  3. 设置常用值 (127.0.0.1)")
    
    choice = input("\n请选择 [1-3]: ")
    if choice == "1":
        ip = input("请输入要添加的 IP: ").strip()
        if ip:
            # 获取当前列表并添加
            try:
                current = json.loads(stdout) if stdout else []
            except:
                current = []
            if ip not in current:
                current.append(ip)
            new_val = json.dumps(current)
            out, err, code = run_cli(["config", "set", "gateway.trustedProxies", new_val, "--json"])
            if code == 0:
                print(f"\n✅ 已添加 {ip}")
            else:
                print(f"\n❌ 失败: {err}")
    elif choice == "2":
        out, err, code = run_cli(["config", "set", "gateway.trustedProxies", "[]", "--json"])
        if code == 0:
            print("\n✅ 已清空")
        else:
            print(f"\n❌ 失败: {err}")
    elif choice == "3":
        out, err, code = run_cli(["config", "set", "gateway.trustedProxies", '["127.0.0.1"]', "--json"])
        if code == 0:
            print("\n✅ 已设置为 [127.0.0.1]")
        else:
            print(f"\n❌ 失败: {err}")
    
    print("⚠️ 需要重启服务后生效")
    pause()

def set_webui_toggle():
    show_header("WebUI 开关")
    print("当前使用 CLI: openclaw config set gateway.controlUi.enabled <true/false>\n")
    
    choice = input("开启 WebUI? (y/n): ").lower()
    if choice in ['y', 'n']:
        val = "true" if choice == 'y' else "false"
        out, err, code = run_cli(["config", "set", "gateway.controlUi.enabled", val])
        if code == 0:
            print(f"\n✅ WebUI {'已开启' if choice == 'y' else '已关闭'}")
        else:
            print(f"\n❌ 设置失败: {err}")
        print("⚠️ 需要重启服务后生效")
    pause()

# --- 主菜单 ---
def main_menu():
    while True:
        show_header("ClawCommander 管理后台")
        
        # 功能导览树
        print("┌─ 📖 功能导览 ─────────────────────────────────────┐")
        print("│                                                    │")
        print("│  OpenClaw                                          │")
        print("│  ├── 资产 ─────── 查看账号/模型/用量状态           │")
        print("│  ├── 资源 ─────── 管理服务商 → 账号 → 模型         │")
        print("│  ├── 路由 ─────── 配置 Agent 使用哪个模型          │")
        print("│  │   ├── 全局默认 (所有 Agent 的基准)              │")
        print("│  │   └── 单独覆盖 (某个 Agent 专属)                │")
        print("│  ├── 子Agent ─── 是否允许主Agent派发子任务         │")
        print("│  ├── 工具 ─────── 搜索/网络工具配置               │")
        print("│  ├── 网关 ─────── 端口/绑定/反代信任/认证          │")
        print("│  └── 系统 ─────── 重启/更新/回滚/向导              │")
        print("│                                                    │")
        print("└────────────────────────────────────────────────────┘")
        print()
        
        print("1. 📊 资产大盘    - 账号状态/模型资产/用量监控")
        print("2. ⚙️ 资源库      - 服务商/账号/模型管理")
        print("3. 🤖 任务指派    - Agent 模型路由配置")
        print("4. 👥 子 Agent    - 开关/并发/白名单")
        print("5. 🧭 工具/搜索  - Web/Search 配置")
        print("6. 🌐 网关设置    - 端口/绑定/代理/认证")
        print("7. 🛠️ 系统辅助    - 重启/更新/回滚")
        print("0. 退出")
        
        choice = input("\n请选择 [0-7]: ")
        
        if choice == "1": assets_dashboard()
        elif choice == "2": resource_inventory()
        elif choice == "3": agent_routing()
        elif choice == "4": subagent_settings()
        elif choice == "5": web_search_config_menu()
        elif choice == "6": gateway_settings()
        elif choice == "7": system_utilities()
        elif choice == "0":
            clear_screen()
            print("再见，Bird!"); sys.exit(0)

def check_environment():
    if not os.path.exists("/.dockerenv") and not os.path.exists("/proc/1/cgroup"):
        show_header("运行环境警告")
        print("⚠️ 检测到你可能正在【宿主机】直接运行此脚本。")
        print("   请使用以下命令进入容器运行：")
        print("   docker exec -it <容器名> python3 /root/.openclaw/workspace/claw-commander.py")
        print("\n   [Enter] 强行继续  [Ctrl+C] 退出")
        try: input()
        except KeyboardInterrupt: sys.exit(0)

if __name__ == "__main__":
    check_environment()
    main_menu()

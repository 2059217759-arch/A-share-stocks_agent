"""日志配置加载 — 直接读取 config.yaml + 提供默认值。

注意：本模块不 import app.config，避免循环引用。
"""

import os
import yaml
from pathlib import Path

# ── 项目根目录 & 默认值 ──────────────────────────────────────────

_project_root = Path(__file__).resolve().parent.parent.parent
_config_path = _project_root / "config.yaml"

DEFAULTS: dict = {
    "console": {"enabled": True, "level": "INFO"},
    "file": {
        "enabled": True,
        "level": "DEBUG",
        "path": str(_project_root / "logs" / "app.log"),
        "max_bytes": 10 * 1024 * 1024,  # 10 MB
        "backup_count": 5,
    },
    "error_file": {
        "enabled": True,
        "path": str(_project_root / "logs" / "error.log"),
        "max_bytes": 10 * 1024 * 1024,
        "backup_count": 3,
    },
    "module_levels": {
        "app.agents": "DEBUG",
        "app.data": "INFO",
        "app.skills": "INFO",
        "app.db": "WARNING",
        "app.analysis": "INFO",
        "app.llm": "INFO",
        "app.favorites": "INFO",
        "app.ui": "INFO",
        "urllib3": "WARNING",
        "httpx": "WARNING",
        "akshare": "WARNING",
        "httpcore": "WARNING",
        "asyncio": "WARNING",
        "openai": "WARNING",
    },
}


def _deep_merge(base: dict, override: dict) -> dict:
    """递归合并 override 到 base。"""
    result = base.copy()
    for k, v in override.items():
        if k in result and isinstance(result[k], dict) and isinstance(v, dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = v
    return result


def load_log_config() -> dict:
    """加载日志配置，合并 config.yaml 中的 logging 段与默认值。

    直接读取 config.yaml（不通过 app.config，避免循环引用）。

    Returns:
        dict — 完整的日志配置字典
    """
    try:
        with open(_config_path) as f:
            full_cfg = yaml.safe_load(f) or {}
        user_cfg = full_cfg.get("logging", {})
    except Exception:
        user_cfg = {}
    cfg = _deep_merge(DEFAULTS, user_cfg)

    # 确保日志目录存在
    for key in ("file", "error_file"):
        if cfg.get(key, {}).get("enabled"):
            log_dir = os.path.dirname(cfg[key]["path"])
            if log_dir:
                os.makedirs(log_dir, exist_ok=True)

    return cfg

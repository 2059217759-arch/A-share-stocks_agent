"""全局配置单例 + 日志系统初始化。

Usage:
    from app.config import get_config
    cfg = get_config()
    db_host = cfg["mysql"]["host"]

    # 日志在模块首次 import 时自动配置完成
    from app.logging import get_logger
    logger = get_logger(__name__)
"""

import yaml
from pathlib import Path

_config_path = Path(__file__).parent.parent / "config.yaml"

# ── 配置单例 ──────────────────────────────────────────────────────

_config: dict | None = None


def get_config() -> dict:
    """获取全局配置（首次调用时加载，后续返回缓存）。"""
    global _config
    if _config is None:
        with open(_config_path) as f:
            _config = yaml.safe_load(f)
    return _config


# ── 日志系统初始化 ───────────────────────────────────────────────
# 在模块首次 import 时自动完成（幂等）

from app.logging import setup_logging  # noqa: E402
setup_logging()

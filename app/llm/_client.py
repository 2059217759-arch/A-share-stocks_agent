"""LLM 客户端构建（共享）"""

import os
import yaml
from pathlib import Path
from openai import OpenAI
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent.parent / ".env")

_config_path = Path(__file__).parent.parent.parent / "config.yaml"


def _load_config():
    with open(_config_path) as f:
        return yaml.safe_load(f)


def build_client() -> OpenAI:
    cfg = _load_config()["llm"]
    return OpenAI(
        api_key=os.getenv("DEEPSEEK_API_KEY"),
        base_url=cfg["api_base"],
    )


def llm_model() -> str:
    return _load_config()["llm"]["model"]

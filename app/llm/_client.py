"""LLM 客户端构建（共享）"""

import os
from pathlib import Path
from openai import OpenAI
from dotenv import load_dotenv
from app.config import get_config

load_dotenv(Path(__file__).parent.parent.parent / ".env")


def build_client() -> OpenAI:
    cfg = get_config()["llm"]
    return OpenAI(
        api_key=os.getenv("DEEPSEEK_API_KEY"),
        base_url=cfg["api_base"],
    )


def llm_model() -> str:
    return get_config()["llm"]["model"]

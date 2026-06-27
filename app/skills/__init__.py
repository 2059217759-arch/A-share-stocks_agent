"""Skills 模块——封装确定性的业务流水线。

与 Tool 的区别：
- Skill：固定流程，每次必然执行，不需要 LLM 决策是否调用
- Tool：暴露给 LLM，由 LLM 根据用户意图决定是否调用
"""

from .technical import TechnicalSkill
from .fundamental import FundamentalSkill

__all__ = ["TechnicalSkill", "FundamentalSkill"]

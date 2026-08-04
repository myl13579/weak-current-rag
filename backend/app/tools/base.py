# backend/app/tools/base.py
from abc import ABC, abstractmethod
from app.models.schemas import ToolResult


class BaseTool(ABC):
    """工具基类 - 所有 Tool 继承此接口"""

    @property
    @abstractmethod
    def name(self) -> str:
        pass

    @property
    @abstractmethod
    def description(self) -> str:
        pass

    @abstractmethod
    async def execute(self, **kwargs) -> ToolResult:
        pass

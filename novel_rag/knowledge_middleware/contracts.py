from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LogicalScopeRequest:
    kind: str
    story_id: str | None = None
    timeline_id: str | None = None


ACTION_PRESENTATION = {
    "analyze_import": ("分析资料", "让 AI 生成可编辑导入建议", "normal"),
    "update_proposal": ("修改建议", "修改分类、内容或版本意图", "normal"),
    "validate_proposal": ("重新检查", "执行确定性校验并生成预览", "normal"),
    "confirm_reference_import": ("加入参考资料", "按当前精确预览发布", "normal"),
    "approve_knowledge_publish": ("确认 Canon 更新", "按当前精确预览修改正式知识", "danger"),
    "cancel_import": ("暂不导入", "取消本次导入，不影响正式资料", "normal"),
    "retry_verification": ("重新验证", "只重试检索和隔离验证", "normal"),
}


from __future__ import annotations

from dataclasses import dataclass

from ..knowledge.contracts import KNOWLEDGE_KIND_TO_DOCUMENT_TYPE


@dataclass(frozen=True)
class LogicalScopeRequest:
    kind: str
    story_id: str | None = None
    timeline_id: str | None = None


ACTION_PRESENTATION = {
    "analyze_import": ("分析资料", "让 AI 生成可编辑导入建议", "normal"),
    "retry_analysis": ("重新分析", "在上次分析失败后重新生成导入建议", "normal"),
    "update_proposal": ("修改建议", "修改分类、内容或版本意图", "normal"),
    "split_proposal_document": ("拆分资料", "由服务端为拆出的资料生成新标识", "normal"),
    "validate_proposal": ("重新检查", "执行确定性校验并生成预览", "normal"),
    "confirm_reference_import": ("加入参考资料", "按当前精确预览发布", "normal"),
    "approve_knowledge_publish": ("确认 Canon 更新", "按当前精确预览修改正式知识", "danger"),
    "cancel_import": ("暂不导入", "取消本次导入，不影响正式资料", "normal"),
    "retry_verification": ("重新验证", "只重试检索和隔离验证", "normal"),
}


STATE_PRESENTATION = {
    "STAGED": ("文件已安全接收", "可以开始分析并生成资料建议。"),
    "ANALYZING": ("正在分析资料", "系统正在生成可编辑的资料建议。"),
    "ANALYSIS_FAILED": ("资料分析失败", "可重新分析，或取消本次导入。"),
    "PROPOSAL_READY": ("资料建议可编辑", "修改后保存，再执行确定性检查。"),
    "VALIDATING": ("正在检查资料建议", "正在验证类型、版本和发布目标。"),
    "VALIDATION_FAILED": ("资料建议需要修改", "请按检查结果修正后重新检查。"),
    "READY_FOR_CONFIRMATION": ("等待精确确认", "版本、冲突和影响预览已生成。"),
    "AWAITING_APPROVAL": ("已确认，等待发布", "精确批准已绑定当前计划。"),
    "PUBLISHING": ("正在发布正式资料", "正在执行受保护的 Knowledge 事务。"),
    "PUBLISH_FAILED": ("资料发布失败", "正式事务未能完成，请查看恢复建议。"),
    "VERIFYING": ("正在验证发布结果", "正在验证索引、隔离和检索证据。"),
    "VERIFICATION_FAILED": ("发布验证失败", "事务已进入受保护的失败处理边界。"),
    "VERIFIED": ("资料已正式发布", "正式资料和检索验证均已完成。"),
    "CANCELLED": ("本次导入已取消", "正式资料没有受到影响。"),
}


KNOWLEDGE_KIND_LABELS = {
    "character_reference": "人物参考资料",
    "world_reference": "世界参考资料",
    "relationship": "关系资料",
    "canon_change": "正式 Canon 更新",
    "outline": "大纲资料",
    "character_state_proposal": "人物状态建议",
    "world_state_proposal": "世界状态建议",
    "writing_rule": "写作规则",
    "judgment_spec": "Judgment 规范",
    "generator_spec": "Generator 规范",
    "audit_spec": "Audit 规范",
    "style_material": "风格材料",
}

if set(KNOWLEDGE_KIND_LABELS) != set(KNOWLEDGE_KIND_TO_DOCUMENT_TYPE):
    missing = sorted(set(KNOWLEDGE_KIND_TO_DOCUMENT_TYPE) - set(KNOWLEDGE_KIND_LABELS))
    extra = sorted(set(KNOWLEDGE_KIND_LABELS) - set(KNOWLEDGE_KIND_TO_DOCUMENT_TYPE))
    raise RuntimeError(
        "Knowledge kind labels are out of sync with the authoritative catalog: "
        f"missing={missing}, extra={extra}"
    )




VALIDATION_ERROR_LABELS = {
    "KNOWLEDGE_SOURCE_STALE": "上传来源已变化，请重新开始本次导入。",
    "KNOWLEDGE_PROPOSAL_EMPTY": "至少需要一份资料建议。",
    "KNOWLEDGE_DOCUMENT_INVALID": "资料建议的结构无效。",
    "KNOWLEDGE_PROPOSAL_ID_INVALID": "资料建议标识缺失或重复。",
    "KNOWLEDGE_KIND_INVALID": "请选择服务端提供的资料类型。",
    "KNOWLEDGE_TYPE_NOT_YET_PUBLISHABLE": "该资料类型目前不能发布。",
    "KNOWLEDGE_TYPE_MISMATCH": "资料类型与发布意图不一致。",
    "KNOWLEDGE_SHARED_TYPE_INVALID": "该资料类型不能发布到共享作用域。",
    "KNOWLEDGE_TITLE_REQUIRED": "请填写资料标题。",
    "KNOWLEDGE_CONTENT_REQUIRED": "请填写资料正文。",
    "KNOWLEDGE_NO_INCLUDED_DOCUMENTS": "至少需要包含一份资料。",
}


DUPLICATE_STATUS_LABELS = {
    "NONE": "新增资料",
    "EXACT_DUPLICATE": "与当前版本完全相同",
    "NEW_VERSION_REQUIRED": "将创建新版本",
    "SAME_DOCUMENT_KEY": "同名资料需要明确版本意图",
}

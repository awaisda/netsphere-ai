from typing import List, Optional
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload
from app.api.deps import get_current_superuser, get_current_active_user, get_db, require_fresh_mfa_session, require_human_session
import logging

from app.core.exceptions import ForbiddenError, NotFoundError, ValidationError, ServiceUnavailableError
from app.services.ai_assistant import (
    TOOL_SPECS,
    ActionError,
    resolve_action,
    send_message as assistant_send_message,
)

logger = logging.getLogger(__name__)
from app.models import AIConversation, AIMessage, AIPendingAction, AITool
from app.core.permissions import has_permission, load_permissions
from app.schemas import (
    ConversationCreate, ConversationResponse, ConversationDetailResponse, ConversationListResponse,
    MessageCreate, MessageResponse,
    AIToolResponse, AIToolListResponse,
    AIPendingActionResponse, ActionDecision, SelfApprovalSetting,
)

router = APIRouter(prefix="/ai", tags=["AI Assistant"])


@router.get("/conversations", response_model=ConversationListResponse)
async def list_conversations(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """List conversations."""
    query = select(AIConversation).where(AIConversation.user_id == current_user.id).order_by(AIConversation.updated_at.desc())
    
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    query = query.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(query)
    conversations = result.scalars().all()
    
    return ConversationListResponse(conversations=conversations)


@router.post("/conversations", response_model=ConversationResponse, status_code=status.HTTP_201_CREATED)
async def create_conversation(
    conv_data: ConversationCreate,
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Create conversation."""
    conversation = AIConversation(
        **conv_data.model_dump(),
        user_id=current_user.id,
    )
    db.add(conversation)
    await db.commit()
    await db.refresh(conversation)
    return conversation


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailResponse)
async def get_conversation(
    conversation_id: UUID,
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Get conversation with messages."""
    result = await db.execute(
        select(AIConversation)
        .options(selectinload(AIConversation.messages))
        .where(AIConversation.id == conversation_id, AIConversation.user_id == current_user.id)
    )
    conversation = result.scalar_one_or_none()
    if not conversation:
        raise NotFoundError("Conversation", str(conversation_id))
    return conversation


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(
    conversation_id: UUID,
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete conversation."""
    conversation = await db.get(AIConversation, conversation_id)
    if not conversation or conversation.user_id != current_user.id:
        raise NotFoundError("Conversation", str(conversation_id))
    
    await db.delete(conversation)
    await db.commit()
    return


@router.post("/conversations/{conversation_id}/messages", response_model=MessageResponse)
async def send_message(
    conversation_id: UUID,
    message_data: MessageCreate,
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Send message to AI assistant."""
    conversation = await db.get(AIConversation, conversation_id)
    if not conversation or conversation.user_id != current_user.id:
        raise NotFoundError("Conversation", str(conversation_id))
    
    content = message_data.content.strip()
    if not content:
        raise ValidationError("Message content is required")

    # Runs the LLM tool-calling loop (OpenAI/Anthropic when AI_API_KEY is set,
    # otherwise a local heuristic that still answers from live network data).
    try:
        assistant_message = await assistant_send_message(db, conversation, current_user, content)
    except Exception as exc:
        await db.rollback()
        logger.exception("AI assistant failed for conversation %s", conversation_id)
        raise ServiceUnavailableError(f"AI assistant error: {exc}")
    if not conversation.title:
        conversation.title = content[:80]
    await db.commit()
    await db.refresh(assistant_message)
    return assistant_message


@router.get("/tools", response_model=AIToolListResponse)
async def list_ai_tools(
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """List available AI tools."""
    result = await db.execute(
        select(AITool).where(AITool.is_enabled == True).order_by(AITool.category, AITool.name)
    )
    return AIToolListResponse(tools=result.scalars().all())

# ---------------------------------------------------------------------------
# Approval queue for AI-proposed changes (from chat or MCP clients)
# ---------------------------------------------------------------------------

@router.get("/actions", response_model=List[AIPendingActionResponse])
async def list_actions(
    status_filter: Optional[str] = Query("pending", alias="status"),
    conversation_id: Optional[UUID] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    current_user = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Actions the caller requested or is allowed to approve."""
    query = select(AIPendingAction).order_by(AIPendingAction.created_at.desc()).limit(limit)
    if status_filter and status_filter != "all":
        query = query.where(AIPendingAction.status == status_filter)
    if conversation_id:
        query = query.where(AIPendingAction.conversation_id == conversation_id)
    actions = (await db.execute(query)).scalars().all()
    permissions = await load_permissions(db, current_user)

    def visible(action: AIPendingAction) -> bool:
        spec = TOOL_SPECS.get(action.tool_name)
        return action.requested_by == current_user.id or (spec is not None and has_permission(permissions, *spec.permission))

    return [action for action in actions if visible(action)]


async def _decide(action_id: UUID, approve: bool, reason: Optional[str], user, db: AsyncSession):
    try:
        action = await resolve_action(db, action_id, user, approve=approve, reason=reason)
    except ActionError as exc:
        await db.commit()  # keep an "expired" transition
        if exc.status_code == 403:
            raise ForbiddenError(str(exc), code="SELF_APPROVAL_FORBIDDEN" if "requested this action" in str(exc) else "FORBIDDEN")
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    start_run = getattr(action, "_start_automation_run", None)
    await db.commit()
    await db.refresh(action)
    if start_run:
        from app.core.dispatch import dispatch_task
        from app.services.automation import execute_run_in_new_session
        from app.tasks.automation import execute_automation_run

        await dispatch_task(execute_automation_run, start_run, local_runner=execute_run_in_new_session)
    return action


@router.get("/settings/self-approval")
async def get_self_approval(current_user = Depends(get_current_superuser), db: AsyncSession = Depends(get_db)):
    from app.models import OrgSetting
    from app.services.ai_assistant import SELF_APPROVAL_KEY

    setting = await db.get(OrgSetting, SELF_APPROVAL_KEY)
    return {"enabled": bool(setting and setting.value.get("enabled") is True)}


@router.put("/settings/self-approval")
async def set_self_approval(
    body: SelfApprovalSetting,
    current_user = Depends(require_fresh_mfa_session),
    db: AsyncSession = Depends(get_db),
):
    """Opt in/out of self-approval for chat-originated actions (off by default; staff + fresh MFA only)."""
    from datetime import datetime, timezone

    from app.models import OrgSetting
    from app.services.ai_assistant import SELF_APPROVAL_KEY

    if not current_user.is_superuser or current_user.tenant_id is not None:
        raise ForbiddenError("Only platform administrators can change this setting")
    setting = await db.get(OrgSetting, SELF_APPROVAL_KEY)
    if setting is None:
        setting = OrgSetting(key=SELF_APPROVAL_KEY, value={})
        db.add(setting)
    setting.value, setting.updated_by, setting.updated_at = {"enabled": body.enabled}, current_user.id, datetime.now(timezone.utc)
    await db.commit()
    return {"enabled": body.enabled}


@router.post("/actions/{action_id}/approve", response_model=AIPendingActionResponse)
async def approve_action(
    action_id: UUID,
    current_user = Depends(require_fresh_mfa_session),
    db: AsyncSession = Depends(get_db),
):
    """Approve and execute an AI-proposed change. Requires the tool's permission."""
    return await _decide(action_id, True, None, current_user, db)


@router.post("/actions/{action_id}/reject", response_model=AIPendingActionResponse)
async def reject_action(
    action_id: UUID,
    body: Optional[ActionDecision] = None,
    current_user = Depends(require_human_session),
    db: AsyncSession = Depends(get_db),
):
    """Reject an AI-proposed change."""
    return await _decide(action_id, False, body.reason if body else None, current_user, db)

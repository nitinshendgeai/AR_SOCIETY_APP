"""The Accounts Agent assistant's API. Every endpoint needs a signed-in user with the manager-and-above permission (the
same as the agent's findings and proposals), takes the society from that user (a platform admin names one), and touches
only the caller's own conversations. The assistant is read-only: there is no endpoint here that changes accounts."""
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.dependencies import require_manager_above
from app.db.session import get_db
from app.models.user import User
from app.modules.accounts_agent.chat import service
from app.modules.accounts_agent.routes.accounts_agent import _sid

router = APIRouter(prefix="/accounts-agent/chat", tags=["Accounts Agent — Assistant chat"])


class ConversationCreate(BaseModel):
    title: Optional[str] = Field(None, max_length=120)


class ConversationUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=120)
    status: Optional[str] = Field(None, pattern="^(active|archived)$")


class MessageIn(BaseModel):
    content: str = Field(..., min_length=1, max_length=4000)        # the service enforces the configured, smaller limit
    request_id: Optional[str] = Field(None, min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")


@router.get("/status")
def chat_status(society_id: Optional[UUID] = None, db: Session = Depends(get_db), user: User = Depends(require_manager_above)):
    """Whether the assistant can answer now and, if not, why. Never returns configuration or keys."""
    return service.status_payload(db, _sid(user, society_id))


@router.post("/conversations", status_code=201)
def create_conversation(data: ConversationCreate, society_id: Optional[UUID] = None, db: Session = Depends(get_db),
                        user: User = Depends(require_manager_above)):
    return service.conversation_dict(service.create_conversation(db, user, _sid(user, society_id), data.title))


@router.get("/conversations")
def list_conversations(society_id: Optional[UUID] = None, status: str = Query("active", pattern="^(active|archived)$"),
                       page: int = Query(1, ge=1), page_size: int = Query(30, ge=1, le=100), db: Session = Depends(get_db),
                       user: User = Depends(require_manager_above)):
    return service.list_conversations(db, user, _sid(user, society_id), status, page, page_size)


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: UUID, society_id: Optional[UUID] = None, db: Session = Depends(get_db),
                     user: User = Depends(require_manager_above)):
    return service.list_messages(db, user, _sid(user, society_id), conversation_id, service.permissions_of(user))


@router.patch("/conversations/{conversation_id}")
def update_conversation(conversation_id: UUID, data: ConversationUpdate, society_id: Optional[UUID] = None,
                        db: Session = Depends(get_db), user: User = Depends(require_manager_above)):
    return service.conversation_dict(service.update_conversation(db, user, _sid(user, society_id), conversation_id,
                                                                  title=data.title, status=data.status))


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: UUID, society_id: Optional[UUID] = None, db: Session = Depends(get_db),
                        user: User = Depends(require_manager_above)):
    service.delete_conversation(db, user, _sid(user, society_id), conversation_id)


@router.post("/conversations/{conversation_id}/messages")
def send_message(conversation_id: UUID, data: MessageIn, society_id: Optional[UUID] = None, db: Session = Depends(get_db),
                 user: User = Depends(require_manager_above)):
    """Ask a question. The answer is explanation and references only; nothing is changed. 200 with `ai_available: false`
    when the assistant is off for this deployment or society (nothing is stored); 429 / 503 / 504 when the provider could
    not answer (the question is kept; send it again with the same `request_id`)."""
    return service.send_message(db, user, _sid(user, society_id), conversation_id, data.content, data.request_id)

"""Conversations with the Accounts Agent's assistant. A conversation belongs to ONE society and ONE user and is visible
to nobody else (not to other users of the society, not to administrators). Messages hold the words exchanged, the model
and token counts, and the sources the answer used; never an API key, a prompt, raw tool output or a database row."""
from sqlalchemy import JSON, Column, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID

from app.db.base import Base, TimestampMixin

CONVERSATION_STATUSES = ("active", "archived")
MESSAGE_ROLES = ("user", "assistant")
# pending: being answered · ok: answered · failed: the provider could not answer (the question can be sent again)
# refused: a request to change financial records, answered with the proper workflow, without calling the provider
MESSAGE_STATUSES = ("pending", "ok", "failed", "refused")


class AgentChatConversation(Base, TimestampMixin):
    __tablename__ = "accounts_agent_chat_conversations"
    __table_args__ = (Index("ix_agent_chat_conv_owner", "society_id", "user_id", "status", "last_message_at"),)

    society_id      = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id         = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title           = Column(String(120), nullable=False)
    status          = Column(String(10), nullable=False, default="active", server_default="active")
    message_count   = Column(Integer, nullable=False, default=0, server_default="0")
    last_message_at = Column(DateTime, nullable=True)
    # What this conversation has used, kept as it happens (the server enforces the per-conversation limits from these):
    # tokens the provider reported (failed attempts included), questions asked, and how each was answered.
    input_tokens    = Column(Integer, nullable=False, default=0, server_default="0")
    output_tokens   = Column(Integer, nullable=False, default=0, server_default="0")
    question_count  = Column(Integer, nullable=False, default=0, server_default="0")
    local_answers   = Column(Integer, nullable=False, default=0, server_default="0")   # from the app's own records: 0 tokens
    ai_answers      = Column(Integer, nullable=False, default=0, server_default="0")   # a provider request was made


class AgentChatMessage(Base, TimestampMixin):
    __tablename__ = "accounts_agent_chat_messages"
    __table_args__ = (
        UniqueConstraint("conversation_id", "request_id", "role", name="uq_agent_chat_request"),
        Index("ix_agent_chat_msg_conv", "conversation_id", "created_at"),
    )

    conversation_id = Column(UUID(as_uuid=True), ForeignKey("accounts_agent_chat_conversations.id", ondelete="CASCADE"),
                             nullable=False)
    society_id      = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id         = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    role            = Column(String(10), nullable=False)
    content         = Column(Text, nullable=False)
    status          = Column(String(10), nullable=False, default="ok", server_default="ok")
    request_id      = Column(String(64), nullable=True)          # the app's id for one send: a repeat does not run twice
    model           = Column(String(60), nullable=True)
    input_tokens    = Column(Integer, nullable=True)
    output_tokens   = Column(Integer, nullable=True)
    # The sources of an answer, as the SERVER found them (never as the model wrote them):
    #   {"citations": [knowledge citations], "references": [{"type": "finding"|"proposal", "id", "label"}],
    #    "tools": [names called], "access": "manager_above" | "admin_committee"}
    sources         = Column(JSON, nullable=True)
    # The lowest permission needed to see what the answer says. If the reader no longer holds it, the answer is withheld.
    access          = Column(String(20), nullable=False, default="manager_above", server_default="manager_above")
    # Tokens held back for a question while the provider is being asked (so two simultaneous questions cannot both spend
    # the same remaining allowance). Cleared when the question finishes; ignored once reserved_until has passed.
    reserved_tokens = Column(Integer, nullable=True)
    reserved_until  = Column(DateTime, nullable=True)

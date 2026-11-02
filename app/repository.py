import json
import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any

import asyncpg


class TurnStatus(str, Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class MessageRole(str, Enum):
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"
    SYSTEM = "system"


class MessageType(str, Enum):
    USER_INPUT = "user_input"
    ASSISTANT_RESPONSE = "assistant_response"
    LLM_CALL = "llm_call"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    SYSTEM = "system"


@dataclass
class Conversation:
    id: uuid.UUID
    user_id: int
    title: str
    created_at: datetime
    updated_at: datetime
    last_message_at: datetime
    summary: str | None = None


@dataclass
class Turn:
    id: uuid.UUID
    conversation_id: uuid.UUID
    turn_number: int
    status: TurnStatus
    started_at: datetime
    created_at: datetime
    metadata: dict[str, Any]
    completed_at: datetime | None = None


@dataclass
class Message:
    id: uuid.UUID
    turn_id: uuid.UUID
    conversation_id: uuid.UUID
    execution_id: uuid.UUID
    role: MessageRole
    type: MessageType
    content: str
    created_at: datetime
    sequence: int
    metadata: dict[str, Any]
    token_count: int | None = None


@dataclass
class ActiveTurn:
    conversation_id: uuid.UUID
    turn_id: uuid.UUID
    execution_id: uuid.UUID


def conversation_title(prompt: str) -> str:
    title = " ".join(prompt.split())
    if len(title) <= 100:
        return title
    return title[:97] + "..."


def _metadata_json(metadata: Any) -> str:
    if metadata is None:
        return "{}"
    try:
        return json.dumps(metadata, default=str)
    except Exception as e:
        raise ValueError(f"marshal message metadata: {e}") from e


def parse_or_derive_uuid(raw: str | uuid.UUID | None) -> uuid.UUID:
    """Parse a valid UUID string, generate a new UUID if empty/None, or derive a deterministic UUIDv5."""
    if isinstance(raw, uuid.UUID):
        return raw
    s = (raw or "").strip()
    if not s:
        return uuid.uuid4()
    try:
        return uuid.UUID(s)
    except ValueError:
        return uuid.uuid5(uuid.NAMESPACE_OID, s)


class ConversationRepository:
    """Owns the durable transcript (conversations, turns, messages).
    Uses the existing users(id) foreign key and does not duplicate the user schema."""

    def __init__(self, pool: asyncpg.Pool | None = None):
        self.pool = pool

    @classmethod
    async def create(cls, dsn: str, max_size: int = 10) -> "ConversationRepository":
        pool = await asyncpg.create_pool(dsn, min_size=1, max_size=max_size)
        return cls(pool)

    async def close(self) -> None:
        if self.pool:
            await self.pool.close()
            self.pool = None

    async def start_turn(
        self,
        conversation_id: uuid.UUID,
        user_id: int,
        execution_id: uuid.UUID,
        prompt: str,
    ) -> ActiveTurn:
        if self.pool is None:
            raise RuntimeError("ConversationRepository pool is not initialized")

        async with self.pool.acquire() as conn:
            async with conn.transaction():
                # Ensure session is read-write in case the connection role defaults to read-only
                await conn.execute("SET LOCAL transaction_read_only = off")

                await conn.execute(
                    """
                    INSERT INTO public.conversations (id, user_id, title)
                    VALUES ($1, $2, $3)
                    ON CONFLICT (id) DO UPDATE SET updated_at = NOW()
                    WHERE public.conversations.user_id = EXCLUDED.user_id
                    """,
                    conversation_id,
                    user_id,
                    conversation_title(prompt),
                )

                # Locking the parent makes the per-conversation turn number safe when two
                # requests for the same conversation arrive concurrently.
                owner_id = await conn.fetchval(
                    "SELECT user_id FROM public.conversations WHERE id = $1 FOR UPDATE",
                    conversation_id,
                )
                if owner_id is None:
                    raise RuntimeError("lock conversation: conversation not found")
                if int(owner_id) != int(user_id):
                    raise PermissionError("conversation belongs to another user")

                turn_number = await conn.fetchval(
                    "SELECT COALESCE(MAX(turn_number), 0) + 1 FROM public.turns WHERE conversation_id = $1",
                    conversation_id,
                )
                turn_id = uuid.uuid4()
                await conn.execute(
                    """
                    INSERT INTO public.turns (id, conversation_id, turn_number, status)
                    VALUES ($1, $2, $3, $4)
                    """,
                    turn_id,
                    conversation_id,
                    int(turn_number),
                    TurnStatus.RUNNING.value,
                )

                await self._insert_message(
                    conn,
                    turn_id=turn_id,
                    conversation_id=conversation_id,
                    execution_id=execution_id,
                    role=MessageRole.USER,
                    message_type=MessageType.USER_INPUT,
                    content=prompt,
                    token_count=None,
                    metadata=None,
                )

                await conn.execute(
                    "UPDATE public.conversations SET updated_at = NOW(), last_message_at = NOW() WHERE id = $1",
                    conversation_id,
                )

        return ActiveTurn(
            conversation_id=conversation_id,
            turn_id=turn_id,
            execution_id=execution_id,
        )

    async def append_message(
        self,
        turn: ActiveTurn,
        role: MessageRole | str,
        message_type: MessageType | str,
        content: str,
        token_count: int | None = None,
        metadata: Any = None,
    ) -> None:
        if self.pool is None:
            raise RuntimeError("ConversationRepository pool is not initialized")

        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("SET LOCAL transaction_read_only = off")
                await self._insert_message(
                    conn,
                    turn_id=turn.turn_id,
                    conversation_id=turn.conversation_id,
                    execution_id=turn.execution_id,
                    role=role,
                    message_type=message_type,
                    content=content,
                    token_count=token_count,
                    metadata=metadata,
                )
                await conn.execute(
                    "UPDATE public.conversations SET updated_at = NOW(), last_message_at = NOW() WHERE id = $1",
                    turn.conversation_id,
                )

    async def complete_turn(
        self,
        turn: ActiveTurn,
        status: TurnStatus | str,
        metadata: Any = None,
    ) -> None:
        if self.pool is None:
            raise RuntimeError("ConversationRepository pool is not initialized")

        data = _metadata_json(metadata)
        status_val = status.value if isinstance(status, TurnStatus) else str(status)

        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("SET LOCAL transaction_read_only = off")
                await conn.execute(
                    """
                    UPDATE public.turns
                    SET status = $2, completed_at = NOW(), metadata = $3::jsonb
                    WHERE id = $1
                    """,
                    turn.turn_id,
                    status_val,
                    data,
                )

    async def _insert_message(
        self,
        conn: asyncpg.Connection,
        *,
        turn_id: uuid.UUID,
        conversation_id: uuid.UUID,
        execution_id: uuid.UUID,
        role: MessageRole | str,
        message_type: MessageType | str,
        content: str,
        token_count: int | None,
        metadata: Any,
    ) -> None:
        data = _metadata_json(metadata)
        role_val = role.value if isinstance(role, MessageRole) else str(role)
        type_val = message_type.value if isinstance(message_type, MessageType) else str(message_type)

        # All writers for a turn serialize on its row, making sequence stable even
        # if callbacks run concurrently.
        await conn.execute("SELECT 1 FROM public.turns WHERE id = $1 FOR UPDATE", turn_id)
        sequence = await conn.fetchval(
            "SELECT COALESCE(MAX(sequence), 0) + 1 FROM public.messages WHERE turn_id = $1",
            turn_id,
        )
        await conn.execute(
            """
            INSERT INTO public.messages (
                id, turn_id, conversation_id, execution_id,
                role, type, content, token_count, sequence, metadata
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10::jsonb)
            """,
            uuid.uuid4(),
            turn_id,
            conversation_id,
            execution_id,
            role_val,
            type_val,
            content or "",
            token_count,
            int(sequence),
            data,
        )


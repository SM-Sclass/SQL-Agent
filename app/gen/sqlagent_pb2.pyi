from google.protobuf.internal import containers as _containers
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class QueryRequest(_message.Message):
    __slots__ = ("question", "conversation_id", "request_id", "claims", "constraints", "original_query", "context")
    QUESTION_FIELD_NUMBER: _ClassVar[int]
    CONVERSATION_ID_FIELD_NUMBER: _ClassVar[int]
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    CLAIMS_FIELD_NUMBER: _ClassVar[int]
    CONSTRAINTS_FIELD_NUMBER: _ClassVar[int]
    ORIGINAL_QUERY_FIELD_NUMBER: _ClassVar[int]
    CONTEXT_FIELD_NUMBER: _ClassVar[int]
    question: str
    conversation_id: str
    request_id: str
    claims: VerifiedClaims
    constraints: PolicyConstraints
    original_query: str
    context: ContextSnapshot
    def __init__(self, question: _Optional[str] = ..., conversation_id: _Optional[str] = ..., request_id: _Optional[str] = ..., claims: _Optional[_Union[VerifiedClaims, _Mapping]] = ..., constraints: _Optional[_Union[PolicyConstraints, _Mapping]] = ..., original_query: _Optional[str] = ..., context: _Optional[_Union[ContextSnapshot, _Mapping]] = ...) -> None: ...

class VerifiedClaims(_message.Message):
    __slots__ = ("user_id", "role")
    USER_ID_FIELD_NUMBER: _ClassVar[int]
    ROLE_FIELD_NUMBER: _ClassVar[int]
    user_id: int
    role: str
    def __init__(self, user_id: _Optional[int] = ..., role: _Optional[str] = ...) -> None: ...

class PolicyConstraints(_message.Message):
    __slots__ = ("allowed_domains", "allowed_operations", "scope", "policy_decision_id")
    ALLOWED_DOMAINS_FIELD_NUMBER: _ClassVar[int]
    ALLOWED_OPERATIONS_FIELD_NUMBER: _ClassVar[int]
    SCOPE_FIELD_NUMBER: _ClassVar[int]
    POLICY_DECISION_ID_FIELD_NUMBER: _ClassVar[int]
    allowed_domains: _containers.RepeatedScalarFieldContainer[str]
    allowed_operations: _containers.RepeatedScalarFieldContainer[str]
    scope: str
    policy_decision_id: str
    def __init__(self, allowed_domains: _Optional[_Iterable[str]] = ..., allowed_operations: _Optional[_Iterable[str]] = ..., scope: _Optional[str] = ..., policy_decision_id: _Optional[str] = ...) -> None: ...

class QueryEvent(_message.Message):
    __slots__ = ("status", "sql", "result", "answer_chunk", "final", "error")
    STATUS_FIELD_NUMBER: _ClassVar[int]
    SQL_FIELD_NUMBER: _ClassVar[int]
    RESULT_FIELD_NUMBER: _ClassVar[int]
    ANSWER_CHUNK_FIELD_NUMBER: _ClassVar[int]
    FINAL_FIELD_NUMBER: _ClassVar[int]
    ERROR_FIELD_NUMBER: _ClassVar[int]
    status: StatusUpdate
    sql: GeneratedSQL
    result: ResultSet
    answer_chunk: AnswerChunk
    final: FinalResponse
    error: ErrorInfo
    def __init__(self, status: _Optional[_Union[StatusUpdate, _Mapping]] = ..., sql: _Optional[_Union[GeneratedSQL, _Mapping]] = ..., result: _Optional[_Union[ResultSet, _Mapping]] = ..., answer_chunk: _Optional[_Union[AnswerChunk, _Mapping]] = ..., final: _Optional[_Union[FinalResponse, _Mapping]] = ..., error: _Optional[_Union[ErrorInfo, _Mapping]] = ...) -> None: ...

class StatusUpdate(_message.Message):
    __slots__ = ("stage", "message")
    STAGE_FIELD_NUMBER: _ClassVar[int]
    MESSAGE_FIELD_NUMBER: _ClassVar[int]
    stage: str
    message: str
    def __init__(self, stage: _Optional[str] = ..., message: _Optional[str] = ...) -> None: ...

class GeneratedSQL(_message.Message):
    __slots__ = ("sql", "attempt")
    SQL_FIELD_NUMBER: _ClassVar[int]
    ATTEMPT_FIELD_NUMBER: _ClassVar[int]
    sql: str
    attempt: int
    def __init__(self, sql: _Optional[str] = ..., attempt: _Optional[int] = ...) -> None: ...

class Row(_message.Message):
    __slots__ = ("values",)
    VALUES_FIELD_NUMBER: _ClassVar[int]
    values: _containers.RepeatedScalarFieldContainer[str]
    def __init__(self, values: _Optional[_Iterable[str]] = ...) -> None: ...

class ResultSet(_message.Message):
    __slots__ = ("columns", "rows", "row_count", "truncated")
    COLUMNS_FIELD_NUMBER: _ClassVar[int]
    ROWS_FIELD_NUMBER: _ClassVar[int]
    ROW_COUNT_FIELD_NUMBER: _ClassVar[int]
    TRUNCATED_FIELD_NUMBER: _ClassVar[int]
    columns: _containers.RepeatedScalarFieldContainer[str]
    rows: _containers.RepeatedCompositeFieldContainer[Row]
    row_count: int
    truncated: bool
    def __init__(self, columns: _Optional[_Iterable[str]] = ..., rows: _Optional[_Iterable[_Union[Row, _Mapping]]] = ..., row_count: _Optional[int] = ..., truncated: _Optional[bool] = ...) -> None: ...

class AnswerChunk(_message.Message):
    __slots__ = ("text",)
    TEXT_FIELD_NUMBER: _ClassVar[int]
    text: str
    def __init__(self, text: _Optional[str] = ...) -> None: ...

class Usage(_message.Message):
    __slots__ = ("llm_calls", "input_tokens", "output_tokens", "latency_ms")
    LLM_CALLS_FIELD_NUMBER: _ClassVar[int]
    INPUT_TOKENS_FIELD_NUMBER: _ClassVar[int]
    OUTPUT_TOKENS_FIELD_NUMBER: _ClassVar[int]
    LATENCY_MS_FIELD_NUMBER: _ClassVar[int]
    llm_calls: int
    input_tokens: int
    output_tokens: int
    latency_ms: int
    def __init__(self, llm_calls: _Optional[int] = ..., input_tokens: _Optional[int] = ..., output_tokens: _Optional[int] = ..., latency_ms: _Optional[int] = ...) -> None: ...

class FinalResponse(_message.Message):
    __slots__ = ("answer", "sql", "row_count", "usage", "request_id", "state_facts")
    ANSWER_FIELD_NUMBER: _ClassVar[int]
    SQL_FIELD_NUMBER: _ClassVar[int]
    ROW_COUNT_FIELD_NUMBER: _ClassVar[int]
    USAGE_FIELD_NUMBER: _ClassVar[int]
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    STATE_FACTS_FIELD_NUMBER: _ClassVar[int]
    answer: str
    sql: str
    row_count: int
    usage: Usage
    request_id: str
    state_facts: StateFacts
    def __init__(self, answer: _Optional[str] = ..., sql: _Optional[str] = ..., row_count: _Optional[int] = ..., usage: _Optional[_Union[Usage, _Mapping]] = ..., request_id: _Optional[str] = ..., state_facts: _Optional[_Union[StateFacts, _Mapping]] = ...) -> None: ...

class ErrorInfo(_message.Message):
    __slots__ = ("code", "message")
    CODE_FIELD_NUMBER: _ClassVar[int]
    MESSAGE_FIELD_NUMBER: _ClassVar[int]
    code: str
    message: str
    def __init__(self, code: _Optional[str] = ..., message: _Optional[str] = ...) -> None: ...

class StateFacts(_message.Message):
    __slots__ = ("entities", "filters", "last_result", "domain", "available_fields", "result")
    class FiltersEntry(_message.Message):
        __slots__ = ("key", "value")
        KEY_FIELD_NUMBER: _ClassVar[int]
        VALUE_FIELD_NUMBER: _ClassVar[int]
        key: str
        value: str
        def __init__(self, key: _Optional[str] = ..., value: _Optional[str] = ...) -> None: ...
    ENTITIES_FIELD_NUMBER: _ClassVar[int]
    FILTERS_FIELD_NUMBER: _ClassVar[int]
    LAST_RESULT_FIELD_NUMBER: _ClassVar[int]
    DOMAIN_FIELD_NUMBER: _ClassVar[int]
    AVAILABLE_FIELDS_FIELD_NUMBER: _ClassVar[int]
    RESULT_FIELD_NUMBER: _ClassVar[int]
    entities: _containers.RepeatedCompositeFieldContainer[EntityFact]
    filters: _containers.ScalarMap[str, str]
    last_result: _containers.RepeatedScalarFieldContainer[str]
    domain: str
    available_fields: _containers.RepeatedScalarFieldContainer[str]
    result: ResultFacts
    def __init__(self, entities: _Optional[_Iterable[_Union[EntityFact, _Mapping]]] = ..., filters: _Optional[_Mapping[str, str]] = ..., last_result: _Optional[_Iterable[str]] = ..., domain: _Optional[str] = ..., available_fields: _Optional[_Iterable[str]] = ..., result: _Optional[_Union[ResultFacts, _Mapping]] = ...) -> None: ...

class EntityFact(_message.Message):
    __slots__ = ("type", "display_name", "canonical_id")
    TYPE_FIELD_NUMBER: _ClassVar[int]
    DISPLAY_NAME_FIELD_NUMBER: _ClassVar[int]
    CANONICAL_ID_FIELD_NUMBER: _ClassVar[int]
    type: str
    display_name: str
    canonical_id: str
    def __init__(self, type: _Optional[str] = ..., display_name: _Optional[str] = ..., canonical_id: _Optional[str] = ...) -> None: ...

class ResultFacts(_message.Message):
    __slots__ = ("has_more", "page_size")
    HAS_MORE_FIELD_NUMBER: _ClassVar[int]
    PAGE_SIZE_FIELD_NUMBER: _ClassVar[int]
    has_more: bool
    page_size: int
    def __init__(self, has_more: _Optional[bool] = ..., page_size: _Optional[int] = ...) -> None: ...

class ContextSnapshot(_message.Message):
    __slots__ = ("entities", "relationships", "references", "focus", "constraints", "pending", "filters", "last_result")
    class FiltersEntry(_message.Message):
        __slots__ = ("key", "value")
        KEY_FIELD_NUMBER: _ClassVar[int]
        VALUE_FIELD_NUMBER: _ClassVar[int]
        key: str
        value: str
        def __init__(self, key: _Optional[str] = ..., value: _Optional[str] = ...) -> None: ...
    ENTITIES_FIELD_NUMBER: _ClassVar[int]
    RELATIONSHIPS_FIELD_NUMBER: _ClassVar[int]
    REFERENCES_FIELD_NUMBER: _ClassVar[int]
    FOCUS_FIELD_NUMBER: _ClassVar[int]
    CONSTRAINTS_FIELD_NUMBER: _ClassVar[int]
    PENDING_FIELD_NUMBER: _ClassVar[int]
    FILTERS_FIELD_NUMBER: _ClassVar[int]
    LAST_RESULT_FIELD_NUMBER: _ClassVar[int]
    entities: _containers.RepeatedCompositeFieldContainer[ContextEntity]
    relationships: _containers.RepeatedCompositeFieldContainer[ContextRelationship]
    references: _containers.RepeatedCompositeFieldContainer[ContextReference]
    focus: ContextFocus
    constraints: ContextConstraints
    pending: ContextPending
    filters: _containers.ScalarMap[str, str]
    last_result: _containers.RepeatedScalarFieldContainer[str]
    def __init__(self, entities: _Optional[_Iterable[_Union[ContextEntity, _Mapping]]] = ..., relationships: _Optional[_Iterable[_Union[ContextRelationship, _Mapping]]] = ..., references: _Optional[_Iterable[_Union[ContextReference, _Mapping]]] = ..., focus: _Optional[_Union[ContextFocus, _Mapping]] = ..., constraints: _Optional[_Union[ContextConstraints, _Mapping]] = ..., pending: _Optional[_Union[ContextPending, _Mapping]] = ..., filters: _Optional[_Mapping[str, str]] = ..., last_result: _Optional[_Iterable[str]] = ...) -> None: ...

class ContextEntity(_message.Message):
    __slots__ = ("key", "type", "display_name", "provenance", "last_referenced_at", "status", "confidence")
    KEY_FIELD_NUMBER: _ClassVar[int]
    TYPE_FIELD_NUMBER: _ClassVar[int]
    DISPLAY_NAME_FIELD_NUMBER: _ClassVar[int]
    PROVENANCE_FIELD_NUMBER: _ClassVar[int]
    LAST_REFERENCED_AT_FIELD_NUMBER: _ClassVar[int]
    STATUS_FIELD_NUMBER: _ClassVar[int]
    CONFIDENCE_FIELD_NUMBER: _ClassVar[int]
    key: str
    type: str
    display_name: str
    provenance: str
    last_referenced_at: str
    status: str
    confidence: float
    def __init__(self, key: _Optional[str] = ..., type: _Optional[str] = ..., display_name: _Optional[str] = ..., provenance: _Optional[str] = ..., last_referenced_at: _Optional[str] = ..., status: _Optional[str] = ..., confidence: _Optional[float] = ...) -> None: ...

class ContextRelationship(_message.Message):
    __slots__ = ("source_entity_key", "target_entity_key", "type", "provenance", "verified", "created_at", "expires_at")
    SOURCE_ENTITY_KEY_FIELD_NUMBER: _ClassVar[int]
    TARGET_ENTITY_KEY_FIELD_NUMBER: _ClassVar[int]
    TYPE_FIELD_NUMBER: _ClassVar[int]
    PROVENANCE_FIELD_NUMBER: _ClassVar[int]
    VERIFIED_FIELD_NUMBER: _ClassVar[int]
    CREATED_AT_FIELD_NUMBER: _ClassVar[int]
    EXPIRES_AT_FIELD_NUMBER: _ClassVar[int]
    source_entity_key: str
    target_entity_key: str
    type: str
    provenance: str
    verified: bool
    created_at: str
    expires_at: str
    def __init__(self, source_entity_key: _Optional[str] = ..., target_entity_key: _Optional[str] = ..., type: _Optional[str] = ..., provenance: _Optional[str] = ..., verified: _Optional[bool] = ..., created_at: _Optional[str] = ..., expires_at: _Optional[str] = ...) -> None: ...

class ContextReference(_message.Message):
    __slots__ = ("id", "kind", "target_id", "status", "created_at", "updated_at", "expires_at")
    ID_FIELD_NUMBER: _ClassVar[int]
    KIND_FIELD_NUMBER: _ClassVar[int]
    TARGET_ID_FIELD_NUMBER: _ClassVar[int]
    STATUS_FIELD_NUMBER: _ClassVar[int]
    CREATED_AT_FIELD_NUMBER: _ClassVar[int]
    UPDATED_AT_FIELD_NUMBER: _ClassVar[int]
    EXPIRES_AT_FIELD_NUMBER: _ClassVar[int]
    id: str
    kind: str
    target_id: str
    status: str
    created_at: str
    updated_at: str
    expires_at: str
    def __init__(self, id: _Optional[str] = ..., kind: _Optional[str] = ..., target_id: _Optional[str] = ..., status: _Optional[str] = ..., created_at: _Optional[str] = ..., updated_at: _Optional[str] = ..., expires_at: _Optional[str] = ...) -> None: ...

class ContextFocus(_message.Message):
    __slots__ = ("primary_entity_keys", "current_domain", "current_task")
    PRIMARY_ENTITY_KEYS_FIELD_NUMBER: _ClassVar[int]
    CURRENT_DOMAIN_FIELD_NUMBER: _ClassVar[int]
    CURRENT_TASK_FIELD_NUMBER: _ClassVar[int]
    primary_entity_keys: _containers.RepeatedScalarFieldContainer[str]
    current_domain: str
    current_task: str
    def __init__(self, primary_entity_keys: _Optional[_Iterable[str]] = ..., current_domain: _Optional[str] = ..., current_task: _Optional[str] = ...) -> None: ...

class ContextConstraints(_message.Message):
    __slots__ = ("turn", "task", "conversation")
    TURN_FIELD_NUMBER: _ClassVar[int]
    TASK_FIELD_NUMBER: _ClassVar[int]
    CONVERSATION_FIELD_NUMBER: _ClassVar[int]
    turn: _containers.RepeatedCompositeFieldContainer[ContextConstraint]
    task: _containers.RepeatedCompositeFieldContainer[ContextConstraint]
    conversation: _containers.RepeatedCompositeFieldContainer[ContextConstraint]
    def __init__(self, turn: _Optional[_Iterable[_Union[ContextConstraint, _Mapping]]] = ..., task: _Optional[_Iterable[_Union[ContextConstraint, _Mapping]]] = ..., conversation: _Optional[_Iterable[_Union[ContextConstraint, _Mapping]]] = ...) -> None: ...

class ContextConstraint(_message.Message):
    __slots__ = ("value", "provenance", "updated_at", "expires_at")
    VALUE_FIELD_NUMBER: _ClassVar[int]
    PROVENANCE_FIELD_NUMBER: _ClassVar[int]
    UPDATED_AT_FIELD_NUMBER: _ClassVar[int]
    EXPIRES_AT_FIELD_NUMBER: _ClassVar[int]
    value: str
    provenance: str
    updated_at: str
    expires_at: str
    def __init__(self, value: _Optional[str] = ..., provenance: _Optional[str] = ..., updated_at: _Optional[str] = ..., expires_at: _Optional[str] = ...) -> None: ...

class ContextPending(_message.Message):
    __slots__ = ("requires_clarification", "unresolved_references")
    REQUIRES_CLARIFICATION_FIELD_NUMBER: _ClassVar[int]
    UNRESOLVED_REFERENCES_FIELD_NUMBER: _ClassVar[int]
    requires_clarification: bool
    unresolved_references: _containers.RepeatedCompositeFieldContainer[ContextUnresolvedReference]
    def __init__(self, requires_clarification: _Optional[bool] = ..., unresolved_references: _Optional[_Iterable[_Union[ContextUnresolvedReference, _Mapping]]] = ...) -> None: ...

class ContextUnresolvedReference(_message.Message):
    __slots__ = ("text", "created_at")
    TEXT_FIELD_NUMBER: _ClassVar[int]
    CREATED_AT_FIELD_NUMBER: _ClassVar[int]
    text: str
    created_at: str
    def __init__(self, text: _Optional[str] = ..., created_at: _Optional[str] = ...) -> None: ...

class ContextOperation(_message.Message):
    __slots__ = ("type", "entity", "relationship", "reference", "focus", "pending", "constraint", "constraint_scope", "reference_id", "entity_key")
    class Type(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
        __slots__ = ()
        TYPE_UNSPECIFIED: _ClassVar[ContextOperation.Type]
        UPSERT_ENTITY: _ClassVar[ContextOperation.Type]
        ADD_RELATIONSHIP: _ClassVar[ContextOperation.Type]
        ADD_REFERENCE: _ClassVar[ContextOperation.Type]
        SET_FOCUS: _ClassVar[ContextOperation.Type]
        SET_PENDING: _ClassVar[ContextOperation.Type]
        ADD_CONSTRAINT: _ClassVar[ContextOperation.Type]
        RESOLVE_REFERENCE: _ClassVar[ContextOperation.Type]
        TOUCH_ENTITY: _ClassVar[ContextOperation.Type]
    TYPE_UNSPECIFIED: ContextOperation.Type
    UPSERT_ENTITY: ContextOperation.Type
    ADD_RELATIONSHIP: ContextOperation.Type
    ADD_REFERENCE: ContextOperation.Type
    SET_FOCUS: ContextOperation.Type
    SET_PENDING: ContextOperation.Type
    ADD_CONSTRAINT: ContextOperation.Type
    RESOLVE_REFERENCE: ContextOperation.Type
    TOUCH_ENTITY: ContextOperation.Type
    TYPE_FIELD_NUMBER: _ClassVar[int]
    ENTITY_FIELD_NUMBER: _ClassVar[int]
    RELATIONSHIP_FIELD_NUMBER: _ClassVar[int]
    REFERENCE_FIELD_NUMBER: _ClassVar[int]
    FOCUS_FIELD_NUMBER: _ClassVar[int]
    PENDING_FIELD_NUMBER: _ClassVar[int]
    CONSTRAINT_FIELD_NUMBER: _ClassVar[int]
    CONSTRAINT_SCOPE_FIELD_NUMBER: _ClassVar[int]
    REFERENCE_ID_FIELD_NUMBER: _ClassVar[int]
    ENTITY_KEY_FIELD_NUMBER: _ClassVar[int]
    type: ContextOperation.Type
    entity: ContextEntity
    relationship: ContextRelationship
    reference: ContextReference
    focus: ContextFocus
    pending: ContextPending
    constraint: ContextConstraint
    constraint_scope: str
    reference_id: str
    entity_key: str
    def __init__(self, type: _Optional[_Union[ContextOperation.Type, str]] = ..., entity: _Optional[_Union[ContextEntity, _Mapping]] = ..., relationship: _Optional[_Union[ContextRelationship, _Mapping]] = ..., reference: _Optional[_Union[ContextReference, _Mapping]] = ..., focus: _Optional[_Union[ContextFocus, _Mapping]] = ..., pending: _Optional[_Union[ContextPending, _Mapping]] = ..., constraint: _Optional[_Union[ContextConstraint, _Mapping]] = ..., constraint_scope: _Optional[str] = ..., reference_id: _Optional[str] = ..., entity_key: _Optional[str] = ...) -> None: ...

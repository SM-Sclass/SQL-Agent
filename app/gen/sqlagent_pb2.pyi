from google.protobuf.internal import containers as _containers
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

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

class QueryRequest(_message.Message):
    __slots__ = ("question", "conversation_id", "request_id", "claims", "constraints")
    QUESTION_FIELD_NUMBER: _ClassVar[int]
    CONVERSATION_ID_FIELD_NUMBER: _ClassVar[int]
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    CLAIMS_FIELD_NUMBER: _ClassVar[int]
    CONSTRAINTS_FIELD_NUMBER: _ClassVar[int]
    question: str
    conversation_id: str
    request_id: str
    claims: VerifiedClaims
    constraints: PolicyConstraints
    def __init__(self, question: _Optional[str] = ..., conversation_id: _Optional[str] = ..., request_id: _Optional[str] = ..., claims: _Optional[_Union[VerifiedClaims, _Mapping]] = ..., constraints: _Optional[_Union[PolicyConstraints, _Mapping]] = ...) -> None: ...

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
    __slots__ = ("answer", "sql", "row_count", "usage", "request_id")
    ANSWER_FIELD_NUMBER: _ClassVar[int]
    SQL_FIELD_NUMBER: _ClassVar[int]
    ROW_COUNT_FIELD_NUMBER: _ClassVar[int]
    USAGE_FIELD_NUMBER: _ClassVar[int]
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    answer: str
    sql: str
    row_count: int
    usage: Usage
    request_id: str
    def __init__(self, answer: _Optional[str] = ..., sql: _Optional[str] = ..., row_count: _Optional[int] = ..., usage: _Optional[_Union[Usage, _Mapping]] = ..., request_id: _Optional[str] = ...) -> None: ...

class ErrorInfo(_message.Message):
    __slots__ = ("code", "message")
    CODE_FIELD_NUMBER: _ClassVar[int]
    MESSAGE_FIELD_NUMBER: _ClassVar[int]
    code: str
    message: str
    def __init__(self, code: _Optional[str] = ..., message: _Optional[str] = ...) -> None: ...

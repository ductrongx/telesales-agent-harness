"""Turn-local services passed through LangGraph Runtime, not checkpointed state."""
from dataclasses import dataclass, field
from collections.abc import Callable
from datetime import datetime

from ecommerce_callcenter_agent.agent.contracts import IdentityResult
from ecommerce_callcenter_agent.guardrails.pii import PIIVault

@dataclass
class SessionTrust:
    # Kho bảo vệ thông tin cá nhân (PII): Giữ số điện thoại thật, chỉ đưa token đã che cho LLM
    vault: PIIVault = field(default_factory=PIIVault, repr=False)
    # Lưu các thông tin dùng để nhận diện khách: Số điện thoại, mã khách hàng
    identifiers: dict[str, str] = field(default_factory=dict, repr=False)
    # Lưu kết quả xác minh danh tính
    identity: IdentityResult | None = None
    # Ghi nhớ khóa tra cứu đã sử dụng: Tránh tra CRM lặp lại với cùng thông tin
    lookup_key: tuple | None = field(default=None, repr=False)
    # Theo dõi các đơn hàng được tạo trong phiên: Ngăn Agent vô tình tạo cùng đơn hàng hai lần
    created_orders: dict[str, set[str]] = field(default_factory=dict, repr=False)
    # The candidate a caller on a shared identifier introduced themselves as. Kept for the
    # session so a later re-lookup that comes back ambiguous again keeps the same person;
    # cleared whenever the speaker or the identifiers change.
    selected_ref: str | None = field(default=None, repr=False)
    # The phone the request itself carried (the number that called in), as opposed to one the
    # customer typed in chat. Decides whether a new caller counts as verified.
    request_phone: str | None = field(default=None, repr=False)
    open_callbacks: Callable[[str], list[dict]] | None = field(default=None, repr=False)
    callback_clock: Callable[[], datetime] | None = field(default=None, repr=False)
    # Cross-turn append-only request snapshot for this session, enabling prompt-cache hits
    # across turns of the same call (cleared on speaker/identity boundary or failure).
    session_request: dict | None = field(default=None, repr=False)


@dataclass
class LLMContext:
    client: object
    model: str = "fast"
    crm_client: object | None = field(default=None, repr=False)
    rag_client: object | None = field(default=None, repr=False)
    # A store with a live connection: carried here rather than in graph state, which a
    # checkpointer would try to serialise. None means no memory is wired up, which is a
    # different answer from an empty memory and is reported as such.
    memory: object | None = field(default=None, repr=False)
    # Optional adapter for the public RAG search API. None selects the shipped linked search.
    policy_search: object | None = field(default=None, repr=False)
    # Release is read once when the runtime is built; this per-turn list is trace metadata.
    improvement_service: object | None = field(default=None, repr=False)
    improvement_release_id: str | None = None
    used_exemplar_ids: list[str] = field(default_factory=list, repr=False)
    trust: SessionTrust | None = field(default=None, repr=False)
    staff_copilot: bool = False
    owner_guard: Callable[[], bool] | None = field(default=None, repr=False)
    deadline: float | None = None
    final_continuation: bool = False
    #: "speech" when this turn's reply is read aloud (voice call); see ``turn_contract``.
    output_mode: str = "text"
    #: True for the turn that opens a call: the customer has not spoken yet (``open_call_stream``).
    opening_call: bool = False
    approved_quote_snapshot: dict | None = field(default=None, repr=False)
    require_checkout_readback: bool = False
    checkout_readback: dict | None = field(default=None, repr=False)
    executed_calls: list[dict] = field(default_factory=list, repr=False)
    #: The request this turn's last model round sent, extended by the next round so its
    #: cached prefix holds (agent.request.continue_request).
    turn_request: dict | None = field(default=None, repr=False)

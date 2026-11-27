"""Views and safe creation of agent skill documents.

The source of truth stays ``skills/registry.py``: its ``ALLOWED`` tuple is the whitelist of
skill directories and its parser is what the agent itself runs. Creation adds only a new
directory and never modifies the allowlist, runtime cache, existing skills or selection.

A SKILL.md on disk does not mean the agent used it: selection happens per turn in
``skills/selector.py``. So the response states registry facts (allow-listed, parses, digest,
position in the stage order) and leaves runtime activation unasserted.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from pathlib import Path
import re
import tempfile

from fastapi import APIRouter, Request
from pydantic import Field

from ecommerce_callcenter_agent.agent.contracts import ContractModel
from ecommerce_callcenter_agent.api.errors import ApiError, ErrorResponse
from ecommerce_callcenter_agent.skills import registry
from ecommerce_callcenter_agent.skills.selector import STAGE_SKILL_ORDER

router = APIRouter()

_SKILL_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_ERRORS = {status: {"model": ErrorResponse} for status in (404, 422, 503)}


class SkillCreate(ContractModel):
    content: str = Field(min_length=1, max_length=60000)


class SkillView(ContractModel):
    skill_id: str
    name: str
    description: str
    path: str = Field(description="Đường dẫn tương đối từ thư mục skills đã cấu hình.")
    exists: bool
    loadable: bool
    load_error: str | None
    size_bytes: int
    line_count: int
    sha256: str
    digest_version: str | None
    modified_at: str | None
    #: Thứ tự ưu tiên trong selector; None nghĩa là skill không nằm trong vòng chọn theo stage.
    stage_priority: int | None
    #: Có tên trong registry.ALLOWED hay không. Chỉ là một sự thật đọc được, không đổi allowlist:
    #: giao diện cần phân biệt "chưa đăng ký" với "lỗi nạp" mà không phải đọc chuỗi load_error.
    registered: bool
    has_frontmatter: bool
    source: str = "repository"


class SkillDetail(SkillView):
    content: str


class SkillsResponse(ContractModel):
    root: str = Field(description="Nhãn thư mục skills; không tiết lộ đường dẫn máy chủ.")
    total: int
    loadable: int
    stage_order: list[str]
    #: Thư mục nằm trong allowlist nhưng thiếu SKILL.md.
    missing: list[str]
    skills: list[SkillView]


def _root(request: Request) -> Path:
    configured = getattr(request.app.state.settings, "skills_dir", None)
    return Path(configured) if configured else Path(registry.__file__).resolve().parent


def _file(root: Path, skill_id: str) -> Path:
    # registry.ALLOWED là allowlist; skill_id luôn được kiểm trước khi ghép đường dẫn.
    return root / skill_id / "SKILL.md"


def _view(root: Path, skill_id: str, *, with_content: bool = False) -> SkillView | SkillDetail:
    path = _file(root, skill_id)
    if not path.is_file() or root.resolve() not in path.resolve().parents:
        return SkillView(skill_id=skill_id, name=skill_id, description="", path=f"{skill_id}/SKILL.md",
                         exists=False, loadable=False, load_error="Thiếu tệp SKILL.md",
                         size_bytes=0, line_count=0, sha256="", digest_version=None,
                         modified_at=None, stage_priority=_priority(skill_id),
                         registered=skill_id in registry.ALLOWED, has_frontmatter=False)
    raw = path.read_bytes()
    text = raw.decode("utf-8", errors="replace")
    name, description, digest, error = skill_id, "", None, None
    try:
        parsed = registry.load(root).get(skill_id) if skill_id in registry.ALLOWED else registry._parse(path, skill_id)
        if parsed is None:
            error = "Registry không nạp được skill này"
        else:
            name, description, digest = parsed.name, parsed.description, parsed.version
    except registry.SkillError:
        # SkillError includes the server-side SKILL.md path.
        error = "Skill không hợp lệ theo registry."
    except (OSError, ValueError):
        error = "Không đọc được thư mục skills"
    if skill_id not in registry.ALLOWED and error is None:
        error = "Chưa đăng ký trong registry; Agent chưa sử dụng Skill này."
    common = dict(
        skill_id=skill_id, name=name, description=description, path=f"{skill_id}/SKILL.md", exists=True,
        loadable=error is None, load_error=error, size_bytes=len(raw),
        line_count=text.count("\n") + (0 if text.endswith("\n") or not text else 1),
        sha256=hashlib.sha256(raw).hexdigest(), digest_version=digest,
        modified_at=datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat(),
        stage_priority=_priority(skill_id), registered=skill_id in registry.ALLOWED,
        # Các tệp trong repo đang dùng CRLF, nên không so sánh cứng với "---\n".
        has_frontmatter=bool(re.match(r"\A---\r?\n", text)),
    )
    return SkillDetail(**common, content=text) if with_content else SkillView(**common)


def _priority(skill_id: str) -> int | None:
    return STAGE_SKILL_ORDER.index(skill_id) + 1 if skill_id in STAGE_SKILL_ORDER else None


@router.get("/skills", response_model=SkillsResponse, responses=_ERRORS,
            summary="Danh sách skill của agent đọc từ repository (chỉ đọc)")
async def list_skills(request: Request) -> SkillsResponse:
    root = _root(request)
    discovered = {p.name for p in root.iterdir() if p.is_dir() and _SKILL_ID.fullmatch(p.name)
                  and (p / "SKILL.md").is_file()} if root.is_dir() else set()
    views = [_view(root, skill_id) for skill_id in sorted(set(registry.ALLOWED) | discovered)]
    return SkillsResponse(
        root="skills", total=len(views),
        loadable=len([v for v in views if v.loadable]),
        stage_order=list(STAGE_SKILL_ORDER),
        missing=[v.skill_id for v in views if not v.exists],
        skills=views,
    )


@router.post("/skills", status_code=201, responses=_ERRORS,
             summary="Thêm Skill mới vào repository mà không đổi registry")
def create_skill(request: Request, data: SkillCreate) -> dict:
    content = data.content
    normalized = content.replace("\r\n", "\n")
    front = registry._FRONTMATTER.fullmatch(normalized)
    name = registry._NAME.search(front[1]) if front else None
    skill_id = name[1] if name else ""
    if not _SKILL_ID.fullmatch(skill_id) or "\x00" in content:
        raise ApiError(422, "validation_error", "SKILL.md cần frontmatter name hợp lệ (chữ thường, số, dấu gạch ngang).")
    if skill_id in registry.ALLOWED:
        raise ApiError(409, "skill_exists", "Tên Skill đã có trong registry.")
    root = _root(request)
    if not root.is_dir():
        raise ApiError(503, "skills_unavailable", "Không tìm thấy thư mục Skills.")
    try:
        with tempfile.TemporaryDirectory(prefix="skill-validate-") as tmp:
            staged = Path(tmp) / "SKILL.md"
            staged.write_text(normalized, encoding="utf-8")
            registry._parse(staged, skill_id)
    except registry.SkillError as exc:
        raise ApiError(422, "invalid_skill", str(exc).split(": ", 1)[-1]) from None
    except OSError:
        raise ApiError(503, "skill_write_failed", "Không thể kiểm tra tệp Skill.") from None
    folder = root / skill_id
    try:
        folder.mkdir()
    except FileExistsError:
        raise ApiError(409, "skill_exists", "Thư mục Skill đã tồn tại.") from None
    except OSError:
        raise ApiError(503, "skill_write_failed", "Không thể tạo thư mục Skill.") from None
    try:
        with (folder / "SKILL.md").open("x", encoding="utf-8", newline="") as stream:
            stream.write(normalized)
    except OSError:
        (folder / "SKILL.md").unlink(missing_ok=True)
        folder.rmdir()
        raise ApiError(503, "skill_write_failed", "Không thể lưu tệp Skill.") from None
    return {"skill_id": skill_id, "registered": False}


@router.get("/skills/{skill_id}", response_model=SkillDetail, responses=_ERRORS,
            summary="Nội dung nguyên văn của một SKILL.md (chỉ đọc)")
async def read_skill(request: Request, skill_id: str) -> SkillDetail:
    if not _SKILL_ID.match(skill_id):
        raise ApiError(422, "validation_error", "Mã skill không hợp lệ.")
    root = _root(request)
    if not _file(root, skill_id).is_file() or root.resolve() not in _file(root, skill_id).resolve().parents:
        raise ApiError(404, "skill_not_found", "Thiếu tệp SKILL.md của skill này.")
    try:
        return _view(root, skill_id, with_content=True)
    except OSError:
        raise ApiError(503, "skill_unreadable", "Không đọc được tệp SKILL.md.") from None

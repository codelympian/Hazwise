from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.config import Settings, get_settings
from app.core.deps import require_roles
from app.core.roles import Role
from app.db.repositories.base import OrgContext
from app.schemas.errors import error_responses

router = APIRouter(prefix="/system", tags=["system"])


class SystemInfoOut(BaseModel):
    mock_mode: bool


class AiSettingsOut(BaseModel):
    app_env: str
    llm_provider: str
    embedding_model: str


@router.get("/info", response_model=SystemInfoOut)
async def system_info(settings: Settings = Depends(get_settings)) -> SystemInfoOut:
    """Public: only whether AI output is placeholder text, for the mock-mode banner,
    which the login page shows too. Which provider and model run is for admins (ADR-090)."""
    return SystemInfoOut(mock_mode=settings.llm_provider == "mock")


@router.get("/ai", response_model=AiSettingsOut, responses=error_responses(401, 403))
async def ai_settings(
    _admin: OrgContext = Depends(require_roles(Role.ADMIN)),
    settings: Settings = Depends(get_settings),
) -> AiSettingsOut:
    """This deployment's AI provider, embedding model and environment, for admins only.
    The "Show technical details" preference doesn't open it (ADR-090)."""
    return AiSettingsOut(
        app_env=settings.app_env,
        llm_provider=settings.llm_provider,
        embedding_model=settings.embedding_model,
    )

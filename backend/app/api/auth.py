import hashlib
import re
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.documents import get_queue
from app.config import Settings, get_settings
from app.core.deps import AuthState, get_auth
from app.core.password_reset import decode_password_reset_token, token_matches_user
from app.core.rate_limit import hit, limit_per_ip, refund
from app.core.roles import Role, sees_technical_details
from app.core.security import (
    create_session_token,
    hash_password,
    new_csrf_token,
    verify_password,
)
from app.db.models import Organization, User
from app.db.repositories.users import find_user_by_email_for_login
from app.db.session import get_session
from app.logging_config import get_logger
from app.risk.seeding import seed_risk_knowledge
from app.schemas.auth import (
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    OrgOut,
    PreferencesRequest,
    RegisterRequest,
    ResetPasswordRequest,
    SessionOut,
    UserOut,
)
from app.schemas.errors import error_responses
from app.worker.queue import JobQueue

router = APIRouter(prefix="/auth", tags=["auth"])
_log = get_logger(__name__)


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "org"
    return f"{base}-{secrets.token_hex(3)}"


def _start_session(
    response: Response, user: User, org: Organization, settings: Settings
) -> SessionOut:
    csrf = new_csrf_token()
    response.set_cookie(
        key=settings.session_cookie_name,
        value=create_session_token(user.id, csrf, settings, user.session_version),
        max_age=settings.jwt_expire_minutes * 60,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )
    return _session_out(user, org, csrf)


def _session_out(user: User, org: Organization, csrf: str) -> SessionOut:
    return SessionOut(
        user=UserOut.model_validate(user),
        organization=OrgOut.model_validate(org),
        csrf_token=csrf,
        show_technical_details=user.show_technical_details,
        technical_details=sees_technical_details(Role(user.role), user.show_technical_details),
    )


@router.post(
    "/register",
    response_model=SessionOut,
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(409, 429),
    dependencies=[Depends(limit_per_ip("register-ip", "rate_limit_register_ip"))],
)
async def register(
    body: RegisterRequest,
    response: Response,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> SessionOut:
    """Create a new organization with the caller as its admin (ADR-012)."""
    org = Organization(name=body.org_name, slug=_slugify(body.org_name))
    session.add(org)
    await session.flush()
    user = User(
        org_id=org.id,
        email=body.email,
        full_name=body.full_name,
        password_hash=hash_password(body.password),
        role=Role.ADMIN.value,
    )
    session.add(user)
    try:
        # Inside the try: seeding flushes the user first, so a duplicate email can
        # surface here rather than at commit.
        await seed_risk_knowledge(session, org.id)
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Email already registered") from None
    _log.info("org_registered", org_id=str(org.id), user_id=str(user.id))
    return _start_session(response, user, org, settings)


@router.post(
    "/login",
    response_model=SessionOut,
    responses=error_responses(401, 429),
    dependencies=[Depends(limit_per_ip("login-ip", "rate_limit_login_ip"))],
)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> SessionOut:
    # Failed sign-ins per email (ADR-092). Every attempt is counted before the password is
    # checked, and a success is refunded, so only failures add up and parallel guesses
    # can't all slip under the limit. Once an email is locked even the right password
    # waits: a guesser can't tell when they've found it. Unknown emails count the same.
    redis = request.app.state.redis
    attempt = await hit(redis, "login-email", body.email, settings.rate_limit_login_email, settings)

    user = await find_user_by_email_for_login(session, body.email)
    # Always run verify_password, even for unknown emails, so timing doesn't leak existence.
    password_ok = verify_password(body.password, user.password_hash if user else None)
    if user is None or not password_ok or not user.is_active:
        _log.info("login_failed")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    org = (
        await session.execute(select(Organization).where(Organization.id == user.org_id))
    ).scalar_one()
    await refund(redis, attempt)  # only failures count against the email
    _log.info("login_succeeded", user_id=str(user.id), org_id=str(org.id))
    return _start_session(response, user, org, settings)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, responses=error_responses(401, 403))
async def logout(
    response: Response,
    auth: AuthState = Depends(get_auth),
    settings: Settings = Depends(get_settings),
) -> Response:
    response.status_code = status.HTTP_204_NO_CONTENT
    response.delete_cookie(
        settings.session_cookie_name,
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )
    _log.info("logout", user_id=str(auth.user.id))
    return response


@router.post("/password", response_model=SessionOut, responses=error_responses(400, 401, 403))
async def change_password(
    body: ChangePasswordRequest,
    response: Response,
    auth: AuthState = Depends(get_auth),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> SessionOut:
    """Change your own password, sign out your other sessions and keep this one (ADR-073)."""
    if not verify_password(body.current_password, auth.user.password_hash):
        _log.info("password_change_failed", user_id=str(auth.user.id))
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect")
    if verify_password(body.new_password, auth.user.password_hash):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="Choose a password different from your current one"
        )

    # One statement, with the bump done by Postgres: two changes at once can't both
    # read the same version and leave an old session alive.
    await session.execute(
        update(User)
        .where(User.id == auth.user.id)
        .values(
            password_hash=hash_password(body.new_password),
            session_version=User.session_version + 1,
        )
    )
    await session.commit()
    await session.refresh(auth.user)
    _log.info("password_changed", user_id=str(auth.user.id))
    # A fresh session (new token and CSRF token) on the new version keeps this browser signed in.
    return _start_session(response, auth.user, auth.organization, settings)


_INVALID_RESET_LINK = "This reset link is invalid or has expired. Ask for a new one."


@router.post(
    "/password-reset",
    status_code=status.HTTP_202_ACCEPTED,
    response_class=Response,
    responses=error_responses(429, 503),
    dependencies=[Depends(limit_per_ip("password-reset-ip", "rate_limit_password_reset_ip"))],
)
async def request_password_reset(
    body: ForgotPasswordRequest,
    request: Request,
    queue: JobQueue = Depends(get_queue),
    settings: Settings = Depends(get_settings),
) -> Response:
    """Email a reset link if the address has an account (ADR-091).

    The answer is the same 202 for every address: the worker, not this request, finds
    out whether the account exists. One email per address per cooldown, whoever asks.
    """
    # Hashed, so Redis keys don't hold email addresses.
    digest = hashlib.sha256(body.email.encode()).hexdigest()
    cooldown_key = f"password-reset:cooldown:{digest}"
    try:
        if settings.password_reset_cooldown_s > 0:
            fresh = await request.app.state.redis.set(
                cooldown_key, "1", nx=True, ex=settings.password_reset_cooldown_s
            )
            if not fresh:
                _log.info("password_reset_cooldown")
                return Response(status_code=status.HTTP_202_ACCEPTED)
        await queue.enqueue_password_reset(body.email)
    except Exception:
        _log.exception("password_reset_enqueue_failed")
        # A request that queued nothing mustn't block the next try.
        try:
            await request.app.state.redis.delete(cooldown_key)
        except Exception:
            _log.exception("password_reset_cooldown_clear_failed")
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Couldn't send the email right now. Try again in a minute.",
        ) from None
    _log.info("password_reset_requested")
    return Response(status_code=status.HTTP_202_ACCEPTED)


@router.post(
    "/password-reset/confirm",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    responses=error_responses(400, 429),
    dependencies=[
        Depends(limit_per_ip("password-reset-confirm-ip", "rate_limit_password_reset_confirm_ip"))
    ],
)
async def confirm_password_reset(
    body: ResetPasswordRequest,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> Response:
    """Set a new password from an emailed link and end every session (ADR-091).

    No session is started: the person signs in with the new password, which also lets
    their password manager save it.
    """
    claims = decode_password_reset_token(body.token, settings)
    user = await session.get(User, claims.user_id) if claims else None
    if claims is None or user is None or not token_matches_user(claims, user, settings):
        _log.info("password_reset_refused")
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=_INVALID_RESET_LINK)

    # Only if the password is still the one the link was made for: of two requests with
    # the same link, one changes the password and the other updates no row.
    result = await session.execute(
        update(User)
        .where(
            User.id == user.id,
            User.password_hash == user.password_hash,
            User.session_version == user.session_version,
        )
        .values(
            password_hash=hash_password(body.new_password),
            session_version=User.session_version + 1,
        )
    )
    if result.rowcount != 1:  # type: ignore[attr-defined]
        await session.rollback()
        _log.info("password_reset_refused", user_id=str(user.id))
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=_INVALID_RESET_LINK)
    await session.commit()
    _log.info("password_reset_completed", user_id=str(user.id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=SessionOut, responses=error_responses(401))
async def me(auth: AuthState = Depends(get_auth)) -> SessionOut:
    return _session_out(auth.user, auth.organization, auth.csrf_token)


@router.patch("/me/preferences", response_model=SessionOut, responses=error_responses(401, 403))
async def update_preferences(
    body: PreferencesRequest,
    auth: AuthState = Depends(get_auth),
    session: AsyncSession = Depends(get_session),
) -> SessionOut:
    """Change your own preferences (ADR-090). Setting a value twice changes nothing."""
    auth.user.show_technical_details = body.show_technical_details
    await session.commit()
    await session.refresh(auth.user)
    _log.info(
        "preferences_changed",
        user_id=str(auth.user.id),
        show_technical_details=body.show_technical_details,
    )
    return _session_out(auth.user, auth.organization, auth.csrf_token)

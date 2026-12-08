from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..security.audit import record_audit
from ..security.auth import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from ..db.engine import get_session
from ..db.models import User, utcnow

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


class UserOut(BaseModel):
    id: str
    username: str
    display_name: str
    role: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class PasswordChange(BaseModel):
    old_password: str
    new_password: str = Field(min_length=6)


def _out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        role=user.role,
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> TokenResponse:
    user = await session.scalar(select(User).where(User.username == body.username))
    ip = request.client.host if request.client else None
    if user is None or not verify_password(body.password, user.password_hash):
        await record_audit(
            session,
            user_id=user.id if user else None,
            username=body.username,
            action="login_failed",
            ip=ip,
        )
        await session.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户名或密码错误",
        )
    if user.status != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="账号已禁用",
        )
    user.last_login_at = utcnow()
    await record_audit(
        session,
        user_id=user.id,
        username=user.username,
        action="login",
        ip=ip,
    )
    await session.commit()
    settings = request.app.state.settings
    return TokenResponse(
        access_token=create_access_token(
            user.id, user.username, user.role, settings
        ),
        user=_out(user),
    )


@router.get("/me", response_model=UserOut)
async def me(user: dict = Depends(get_current_user)) -> UserOut:
    return UserOut(**user)


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    body: PasswordChange,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    record = await session.get(User, user["id"])
    if record is None or not verify_password(body.old_password, record.password_hash):
        raise HTTPException(status_code=400, detail="原密码错误")
    record.password_hash = hash_password(body.new_password)
    await session.commit()

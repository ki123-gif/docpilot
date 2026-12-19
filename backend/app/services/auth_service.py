from app.core.security import (
    verify_password,
    DUMMY_PASSWORD_HASH,
)
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import get_password_hash
from app.models.user import User


class EmailAlreadyRegisteredError(Exception):
    pass


def register_user(
    db: Session,
    *,
    email: str,
    password: str,
    display_name: str | None = None,
) -> User:
    # 1. 统一邮箱格式
    email = email.strip().lower()

    # 2. 检查邮箱是否已经注册
    existing_user = db.scalar(
        select(User).where(User.email == email)
    )

    if existing_user:
        raise EmailAlreadyRegisteredError()

    # 3. 创建用户对象
    user = User(
        email=email,
        hashed_password=get_password_hash(password),
        display_name=display_name,
    )

    # 4. 保存到数据库
    db.add(user)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()

        # 处理并发注册造成的唯一约束冲突
        if getattr(exc.orig, "sqlstate", None) == "23505":
            raise EmailAlreadyRegisteredError() from exc

        raise

    # 5. 获取数据库生成的字段
    db.refresh(user)

    return user

def authenticate_user(
    db: Session,
    email: str,
    password: str,
) -> User | None:

    email = email.strip().lower()

    user = db.scalar(
        select(User).where(User.email == email)
    )

    if user is None:
        verify_password(password, DUMMY_PASSWORD_HASH)
        return None

    if not verify_password(
        password,
        user.hashed_password,
    ):
        return None

    if not user.is_active:
        return None

    return user

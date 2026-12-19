from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserCreate(BaseModel):
    """用户注册请求数据"""

    email: EmailStr

    password: str = Field(
        min_length=8,
        max_length=128
    )

    display_name: str | None = Field(
        default=None,
        min_length=1,
        max_length=100
    )


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    display_name: str = Field(min_length=1, max_length=100, pattern=r"^[^\x00\r\n]+$")


class UserResponse(BaseModel):
    """用户注册成功后的响应数据"""

    id: UUID
    email: EmailStr
    display_name: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(
        from_attributes=True
    )

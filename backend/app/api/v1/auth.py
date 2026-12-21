from fastapi.security import OAuth2PasswordRequestForm
from app.api.deps import get_current_user
from app.models.user import User
from app.core.security import create_access_token
from app.schemas.token import TokenResponse
from app.services.auth_service import authenticate_user
from fastapi import APIRouter, Depends, HTTPException, Response, status
from app.services.model_client import generation_id
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.user import ProfileUpdate, UserCreate, UserResponse
from app.services.auth_service import (
    EmailAlreadyRegisteredError,
    register_user,
)


router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
)


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
def register(
    user_data: UserCreate,
    db: Session = Depends(get_db),
):
    try:
        user = register_user(
            db,
            email=str(user_data.email),
            password=user_data.password,
            display_name=user_data.display_name,
        )

        return user

    except EmailAlreadyRegisteredError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered",
        ) from None

@router.post(
    "/login",
    response_model=TokenResponse,
)
def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    user = authenticate_user(
        db,
        email=form_data.username,
        password=form_data.password,
    )

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    access_token = create_access_token(
        user_id=str(user.id)
    )

    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
    )

@router.get(
    "/me",
    response_model=UserResponse,
)
def read_current_user(
    response: Response,
    current_user: User = Depends(get_current_user),
):
    response.headers["X-DocPilot-Model"] = generation_id()
    return current_user


@router.patch("/me", response_model=UserResponse)
def update_profile(
    data: ProfileUpdate,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """仅修改当前用户的显示名称。"""
    current_user.display_name = data.display_name
    db.flush()
    result = UserResponse.model_validate(current_user)
    db.commit()
    response.headers["X-DocPilot-Model"] = generation_id()
    return result

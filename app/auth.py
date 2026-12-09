
import os
import re
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from pwdlib import PasswordHash
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import SessionLocal, User, Farm


router = APIRouter()
password_hash = PasswordHash.recommended()

SESSION_SECRET = os.getenv("SESSION_SECRET", "")
if not SESSION_SECRET:
    raise RuntimeError("SESSION_SECRET is missing from backend .env")

serializer = URLSafeTimedSerializer(
    SESSION_SECRET,
    salt="agrivision-auth-session",
)

COOKIE_NAME = "agrivision_session"
SESSION_MAX_AGE = 60 * 60 * 24 * 7
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() == "true"


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class SignupRequest(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    email: str = Field(max_length=255)
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(min_length=1, max_length=128)


class FarmCreateRequest(BaseModel):
    farm_id: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=150)
    location: str | None = Field(default=None, max_length=255)


def user_response(user: User):
    return {
        "user_id": user.id,
        "name": user.name,
        "email": user.email,
    }


def set_session_cookie(response: Response, user: User):
    token = serializer.dumps({"user_id": user.id})

    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
        path="/",
    )


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
):
    token = request.cookies.get(COOKIE_NAME)

    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")

    try:
        payload = serializer.loads(token, max_age=SESSION_MAX_AGE)
        user_id = payload.get("user_id")
    except (BadSignature, SignatureExpired):
        raise HTTPException(status_code=401, detail="Session expired")

    user = db.get(User, user_id)

    if not user:
        raise HTTPException(status_code=401, detail="User not found")

    return user


@router.post("/api/v1/auth/signup", status_code=201)
def signup(data: SignupRequest, db: Session = Depends(get_db)):
    email = data.email.strip().lower()

    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise HTTPException(status_code=422, detail="Enter a valid email address")

    existing = db.scalar(select(User).where(User.email == email))
    if existing:
        raise HTTPException(status_code=409, detail="Email is already registered")

    user = User(
        id=str(uuid4()),
        name=data.name.strip(),
        email=email,
        password_hash=password_hash.hash(data.password),
    )

    db.add(user)
    db.commit()
    db.refresh(user)

    return user_response(user)


@router.post("/api/v1/auth/login")
def login(
    data: LoginRequest,
    response: Response,
    db: Session = Depends(get_db),
):
    email = data.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))

    if not user or not password_hash.verify(
        data.password, user.password_hash
    ):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    set_session_cookie(response, user)
    return user_response(user)


@router.get("/api/v1/auth/me")
def me(user: User = Depends(get_current_user)):
    return user_response(user)


@router.post("/api/v1/auth/logout")
def logout(response: Response):
    response.delete_cookie(
        key=COOKIE_NAME,
        path="/",
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
    )
    return {"message": "Logged out successfully"}


@router.get("/api/v1/farms")
def list_farms(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    farms = db.scalars(
        select(Farm)
        .where(Farm.owner_user_id == user.id)
        .order_by(Farm.created_at.desc())
    ).all()

    return {
        "count": len(farms),
        "farms": [
            {
                "id": farm.id,
                "farm_id": farm.farm_id,
                "name": farm.name,
                "location": farm.location,
                "created_at": (
                    farm.created_at.isoformat()
                    if farm.created_at else None
                ),
            }
            for farm in farms
        ],
    }


@router.post("/api/v1/farms", status_code=201)
def create_farm(
    data: FarmCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    farm_id = data.farm_id.strip()

    existing = db.scalar(
        select(Farm).where(Farm.farm_id == farm_id)
    )
    if existing:
        raise HTTPException(
            status_code=409,
            detail="This farm_id is already registered",
        )

    farm = Farm(
        farm_id=farm_id,
        name=data.name.strip(),
        location=data.location.strip() if data.location else None,
        owner_user_id=user.id,
    )

    db.add(farm)
    db.commit()
    db.refresh(farm)

    return {
        "id": farm.id,
        "farm_id": farm.farm_id,
        "name": farm.name,
        "location": farm.location,
    }

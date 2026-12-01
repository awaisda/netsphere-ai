from datetime import datetime, timedelta, timezone
from typing import Optional, List, Dict, Any
from uuid import UUID
import hashlib
import hmac
import secrets
import bcrypt
import pyotp
import jwt
from pydantic import BaseModel, ValidationError
from app.core.config import settings




class TokenPayload(BaseModel):
    sub: str
    exp: int
    iat: int
    type: str
    scopes: List[str] = []
    roles: List[str] = []
    # Authentication methods used for this session ("pwd", "otp") and when the
    # strongest one happened; approvals require a recent "otp".
    amr: List[str] = []
    auth_time: Optional[int] = None


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


# bcrypt only looks at the first 72 bytes and bcrypt>=4.1 raises for longer input.
# passlib 1.7.4 (unmaintained) crashes against bcrypt>=4.1, so bcrypt is used directly.
_BCRYPT_MAX_BYTES = 72


def _bcrypt_input(value: str) -> bytes:
    return value.encode("utf-8")[:_BCRYPT_MAX_BYTES]


def verify_password(plain_password: str, hashed_password: str) -> bool:
    if not plain_password or not hashed_password:
        return False
    try:
        return bcrypt.checkpw(_bcrypt_input(plain_password), hashed_password.encode("utf-8"))
    except ValueError:
        return False


def get_password_hash(password: str) -> str:
    return bcrypt.hashpw(
        _bcrypt_input(password), bcrypt.gensalt(rounds=settings.BCRYPT_ROUNDS)
    ).decode("utf-8")


def hash_token(token: str) -> str:
    """SHA-256 digest for high-entropy secrets (refresh tokens, API keys).

    These are random and long, so a fast hash is appropriate and avoids bcrypt's
    72-byte truncation (JWTs for the same user share a long common prefix).
    """
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def verify_token_hash(token: str, stored_hash: str) -> bool:
    return hmac.compare_digest(hash_token(token), stored_hash or "")


def validate_password_strength(password: str) -> List[str]:
    errors = []
    if len(password) < settings.PASSWORD_MIN_LENGTH:
        errors.append(f"Password must be at least {settings.PASSWORD_MIN_LENGTH} characters")
    if settings.PASSWORD_REQUIRE_UPPERCASE and not any(c.isupper() for c in password):
        errors.append("Password must contain at least one uppercase letter")
    if settings.PASSWORD_REQUIRE_LOWERCASE and not any(c.islower() for c in password):
        errors.append("Password must contain at least one lowercase letter")
    if settings.PASSWORD_REQUIRE_NUMBERS and not any(c.isdigit() for c in password):
        errors.append("Password must contain at least one number")
    if settings.PASSWORD_REQUIRE_SPECIAL and not any(c in "!@#$%^&*()_+-=[]{}|;:,.<>?" for c in password):
        errors.append("Password must contain at least one special character")
    return errors


JWT_AUDIENCE = "netsphere"


def _sign(claims: Dict[str, Any]) -> str:
    """Sign with the RS key pair when configured, otherwise HS256 with JWT_SECRET_KEY."""
    claims = {**claims, "aud": JWT_AUDIENCE}
    private_key = settings.get_jwt_private_key()
    if private_key:
        return jwt.encode(claims, private_key, algorithm=settings.JWT_ALGORITHM)
    return jwt.encode(claims, settings.JWT_SECRET_KEY, algorithm="HS256")


def create_access_token(
    subject: UUID,
    scopes: List[str] = None,
    roles: List[str] = None,
    expires_delta: Optional[timedelta] = None,
    amr: Optional[List[str]] = None,
    auth_time: Optional[int] = None,
) -> str:
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES)

    to_encode = {
        "sub": str(subject),
        "exp": int(expire.timestamp()),
        "iat": int(datetime.now(timezone.utc).timestamp()),
        "type": "access",
        "scopes": scopes or [],
        "roles": roles or [],
        "amr": amr or ["pwd"],
        "auth_time": auth_time or int(datetime.now(timezone.utc).timestamp()),
    }

    return _sign(to_encode)


def create_refresh_token(subject: UUID) -> str:
    expire = datetime.now(timezone.utc) + timedelta(days=settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS)
    to_encode = {
        "sub": str(subject),
        "exp": int(expire.timestamp()),
        "iat": int(datetime.now(timezone.utc).timestamp()),
        "type": "refresh",
        # Unique id so two refresh tokens issued in the same second still differ.
        "jti": secrets.token_urlsafe(16),
    }

    return _sign(to_encode)


def decode_token(token: str) -> TokenPayload:
    public_key = settings.get_jwt_public_key()
    key, algorithms = (public_key, [settings.JWT_ALGORITHM]) if public_key else (settings.JWT_SECRET_KEY, ["HS256"])
    try:
        payload = jwt.decode(
            token,
            key,
            algorithms=algorithms,
            audience=JWT_AUDIENCE,
            options={"require": ["exp", "iat", "sub", "aud"]},
        )
        return TokenPayload(**payload)
    except jwt.ExpiredSignatureError:
        raise ValueError("Token has expired")
    except (jwt.PyJWTError, ValidationError) as e:
        raise ValueError(f"Invalid token: {str(e)}")


def sign_claims(claims: Dict[str, Any]) -> str:
    return _sign(claims)


def decode_claims(token: str) -> Dict[str, Any]:
    """Verify one of our own signed tokens and return all its claims (including custom ones)."""
    public_key = settings.get_jwt_public_key()
    key, algorithms = (public_key, [settings.JWT_ALGORITHM]) if public_key else (settings.JWT_SECRET_KEY, ["HS256"])
    try:
        return jwt.decode(token, key, algorithms=algorithms, audience=JWT_AUDIENCE, options={"require": ["exp", "iat", "sub", "aud"]})
    except jwt.ExpiredSignatureError:
        raise ValueError("Token has expired")
    except jwt.PyJWTError as exc:
        raise ValueError("Invalid token") from exc


def create_mfa_token(subject: UUID) -> str:
    """Short-lived token proving the password step passed; only valid at /auth/mfa/login."""
    now = datetime.now(timezone.utc)
    to_encode = {
        "sub": str(subject),
        "exp": int((now + timedelta(minutes=5)).timestamp()),
        "iat": int(now.timestamp()),
        "type": "mfa",
    }
    return _sign(to_encode)


def create_token_pair(
    subject: UUID,
    scopes: List[str] = None,
    roles: List[str] = None,
    amr: Optional[List[str]] = None,
    auth_time: Optional[int] = None,
) -> TokenPair:
    access_token = create_access_token(subject, scopes, roles, amr=amr, auth_time=auth_time)
    refresh_token = create_refresh_token(subject)
    return TokenPair(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60
    )


def generate_api_key() -> tuple[str, str, str]:
    prefix = "nsk_"
    random_part = secrets.token_urlsafe(32)
    key = f"{prefix}{random_part}"
    key_hash = hash_token(key)
    key_prefix = prefix + random_part[:8]
    return key, key_hash, key_prefix


def verify_api_key(provided_key: str, stored_hash: str) -> bool:
    return verify_token_hash(provided_key, stored_hash)


def generate_mfa_secret() -> str:
    return pyotp.random_base32()


def get_mfa_uri(email: str, secret: str) -> str:
    totp = pyotp.TOTP(secret)
    return totp.provisioning_uri(name=email, issuer_name=settings.MFA_ISSUER)


def get_mfa_qr_data_uri(uri: str) -> Optional[str]:
    """PNG QR code for an otpauth URI as a data: URI (None if qrcode/Pillow are missing)."""
    try:
        import base64
        import io

        import qrcode

        buffer = io.BytesIO()
        qrcode.make(uri).save(buffer, format="PNG")
        return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
    except Exception:
        return None


def verify_mfa_code(secret: str, code: str, valid_window: int = 1) -> bool:
    totp = pyotp.TOTP(secret)
    return totp.verify(code, valid_window=valid_window)


def generate_backup_codes(count: int = 10) -> List[str]:
    return [secrets.token_hex(4).upper() for _ in range(count)]


def hash_backup_code(code: str) -> str:
    return get_password_hash(code)


def verify_backup_code(provided_code: str, stored_hash: str) -> bool:
    return verify_password(provided_code.upper(), stored_hash)
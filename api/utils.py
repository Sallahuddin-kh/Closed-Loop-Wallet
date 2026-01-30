import jwt
import hashlib
from datetime import datetime, timedelta
from django.conf import settings
from django.contrib.auth import get_user_model

User = get_user_model()


def uuid_to_u128(uuid_obj):
    """
    Convert UUID to u128 decimal string
    UUID is 128 bits, so we can use the int representation
    """
    return str(uuid_obj.int)


def hash64_tenant_id(tenant_id):
    """
    Hash tenant_id to u64 (64-bit integer)
    Uses SHA-256 and takes first 64 bits (8 bytes)
    """
    hash_obj = hashlib.sha256(str(tenant_id).encode('utf-8'))
    # Take first 8 bytes (64 bits) and convert to integer
    hash_bytes = hash_obj.digest()[:8]
    return str(int.from_bytes(hash_bytes, byteorder='big'))


def generate_jwt_token(user):
    """
    Generate a JWT token for a user
    This token can be used for subsequent API requests
    """
    payload = {
        'user_id': user.id,
        'clerk_id': user.clerk_id,
        'email': user.email,
        'role': user.role,
        'tenant_id': str(user.tenant.id) if user.tenant else None,
        'exp': datetime.utcnow() + timedelta(days=7),  # Token expires in 7 days
        'iat': datetime.utcnow(),
    }
    
    token = jwt.encode(payload, settings.SECRET_KEY, algorithm='HS256')
    # Ensure token is a string (PyJWT 2.x returns string, but older versions return bytes)
    if isinstance(token, bytes):
        return token.decode('utf-8')
    return token


def generate_refresh_token(user):
    """
    Generate a refresh token for a user
    """
    payload = {
        'user_id': user.id,
        'clerk_id': user.clerk_id,
        'tenant_id': str(user.tenant.id) if user.tenant else None,
        'type': 'refresh',
        'exp': datetime.utcnow() + timedelta(days=30),  # Refresh token expires in 30 days
        'iat': datetime.utcnow(),
    }
    
    token = jwt.encode(payload, settings.SECRET_KEY, algorithm='HS256')
    # Ensure token is a string (PyJWT 2.x returns string, but older versions return bytes)
    if isinstance(token, bytes):
        return token.decode('utf-8')
    return token


def verify_jwt_token(token):
    """
    Verify and decode a JWT token
    Returns the decoded payload if valid, None otherwise
    """
    if not token:
        return None
    
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=['HS256'])
        return payload
    except jwt.ExpiredSignatureError:
        return None
    except jwt.DecodeError:
        # Token format is invalid
        return None
    except jwt.InvalidTokenError:
        return None
    except Exception:
        # Any other error
        return None

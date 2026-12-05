import base64
import hashlib
import json

from cryptography.fernet import Fernet, InvalidToken


def _state_cipher(secret_key: str) -> Fernet:
    key = base64.urlsafe_b64encode(hashlib.sha256(secret_key.encode()).digest())
    return Fernet(key)


def encrypt_gmail_oauth_state(
    username: str, code_verifier: str, secret_key: str
) -> str:
    payload = json.dumps(
        {"username": username, "code_verifier": code_verifier}
    ).encode()
    return _state_cipher(secret_key).encrypt(payload).decode()


def decrypt_gmail_oauth_state(
    state: str, secret_key: str, max_age: int = 600
) -> dict[str, str]:
    try:
        payload = _state_cipher(secret_key).decrypt(state.encode(), ttl=max_age)
        values = json.loads(payload)
    except (InvalidToken, UnicodeDecodeError, ValueError) as exc:
        raise ValueError("Invalid or expired Gmail authorization state.") from exc

    username = values.get("username") if isinstance(values, dict) else None
    code_verifier = values.get("code_verifier") if isinstance(values, dict) else None
    if not isinstance(username, str) or not username:
        raise ValueError("Gmail authorization state has no username.")
    if not isinstance(code_verifier, str) or not code_verifier:
        raise ValueError("Gmail authorization state has no code verifier.")

    return {"username": username, "code_verifier": code_verifier}

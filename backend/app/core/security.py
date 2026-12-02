from pwdlib import PasswordHash


password_hash = PasswordHash.recommended()


def get_password_hash(password: str) -> str:
    """生成 Argon2id 密码哈希"""
    return password_hash.hash(password)


def verify_password(
    plain_password: str,
    hashed_password: str
) -> bool:
    """验证用户密码"""
    return password_hash.verify(
        plain_password,
        hashed_password
    )

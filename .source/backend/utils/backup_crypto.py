"""Password protection for a backup file.

A protected backup is the normal backup zip, encrypted as a whole and named .pgbackup. The
key comes from the password with scrypt, the content is AES-256-GCM in blocks of 1 MB. Each
block is bound to its place and the last one is marked, so blocks cannot be swapped, left out
or cut off without the file being refused.

    PGBACKUP1 | salt (16) | nonce start (7) | block, block, ... (each 16 bytes longer than its content)

To open one without a running PrivateGlue:

    python -m backend.utils.backup_crypto backup.pgbackup backup.zip
"""
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

MAGIC = b"PGBACKUP1"
SUFFIX = ".pgbackup"
_BLOCK, _TAG, _SALT, _NONCE = 1024 * 1024, 16, 16, 7


class WrongPassword(Exception):
    """The password does not open the file, or the file is damaged. There is no telling which."""


def _cipher(password, salt):
    return AESGCM(Scrypt(salt=salt, length=32, n=2 ** 15, r=8, p=3).derive(password.encode("utf-8")))


def _nonce(start, number, last):
    return start + number.to_bytes(4, "big") + (b"\x01" if last else b"\x00")


def is_encrypted(path):
    try:
        with open(path, "rb") as fh:
            return fh.read(len(MAGIC)) == MAGIC
    except OSError:
        return False


def _blocks(source, size):
    """(number, block, is it the last) for a file read in pieces."""
    number, block = 0, source.read(size)
    while True:
        following = source.read(size)
        yield number, block, not following
        if not following:
            return
        number, block = number + 1, following


def encrypt(source_path, target_path, password):
    salt, start = os.urandom(_SALT), os.urandom(_NONCE)
    cipher = _cipher(password, salt)
    with open(source_path, "rb") as source, open(target_path, "wb") as target:
        target.write(MAGIC + salt + start)
        for number, block, last in _blocks(source, _BLOCK):
            target.write(cipher.encrypt(_nonce(start, number, last), block, MAGIC))


def decrypt(source_path, target_path, password):
    """Raises WrongPassword, and then leaves no half file behind."""
    try:
        with open(source_path, "rb") as source, open(target_path, "wb") as target:
            head = source.read(len(MAGIC) + _SALT + _NONCE)
            if len(head) != len(MAGIC) + _SALT + _NONCE or not head.startswith(MAGIC):
                raise WrongPassword()
            salt, start = head[len(MAGIC):-_NONCE], head[-_NONCE:]
            cipher = _cipher(password, salt)
            for number, block, last in _blocks(source, _BLOCK + _TAG):
                target.write(cipher.decrypt(_nonce(start, number, last), block, MAGIC))
    except (InvalidTag, WrongPassword):
        os.remove(target_path)
        raise WrongPassword() from None


if __name__ == "__main__":
    import getpass
    import sys
    if len(sys.argv) != 3:
        sys.exit("Use: python -m backend.utils.backup_crypto backup.pgbackup backup.zip")
    try:
        decrypt(sys.argv[1], sys.argv[2], getpass.getpass("Password of the backup: "))
    except WrongPassword:
        sys.exit("That password does not open this file, or the file is damaged.")
    print(f"Written: {sys.argv[2]}. It holds the encryption key: delete it when you are done.")

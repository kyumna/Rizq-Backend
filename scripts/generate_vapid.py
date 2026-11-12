"""Generate a VAPID key pair for Web Push. Run once, then copy the two values into the
backend environment (VAPID_PRIVATE_KEY, VAPID_PUBLIC_KEY).

    python scripts/generate_vapid.py
"""
import base64

from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid02


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def main() -> None:
    v = Vapid02()
    v.generate_keys()
    private_raw = v.private_key.private_numbers().private_value.to_bytes(32, "big")
    public_raw = v.public_key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    print(f"VAPID_PRIVATE_KEY={b64url(private_raw)}")
    print(f"VAPID_PUBLIC_KEY={b64url(public_raw)}")


if __name__ == "__main__":
    main()

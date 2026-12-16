"""Print a new Fernet encryption key and a random JWT secret for your .env file."""
import secrets

from cryptography.fernet import Fernet

if __name__ == "__main__":
    print(f"ENCRYPTION_KEY={Fernet.generate_key().decode()}")
    print(f"JWT_SECRET={secrets.token_urlsafe(48)}")
    print(f"META_WEBHOOK_VERIFY_TOKEN={secrets.token_urlsafe(24)}")

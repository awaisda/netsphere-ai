#!/usr/bin/env python3
"""
Generate RSA key pair for JWT RS256 signing.
Run this script to generate keys in the keys/ directory.
"""
import os
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives import serialization

def generate_keys():
    # Generate private key
    private_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
    )
    
    # Serialize private key
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    
    # Serialize public key
    public_key = private_key.public_key()
    public_pem = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    
    # Write keys
    keys_dir = os.path.dirname(os.path.abspath(__file__))
    private_path = os.path.join(keys_dir, "jwt_private.pem")
    public_path = os.path.join(keys_dir, "jwt_public.pem")
    
    with open(private_path, "wb") as f:
        f.write(private_pem)
    
    with open(public_path, "wb") as f:
        f.write(public_pem)
    
    # Set permissions (Unix-like systems)
    try:
        os.chmod(private_path, 0o600)
        os.chmod(public_path, 0o644)
    except:
        pass
    
    print(f"Private key written to: {private_path}")
    print(f"Public key written to: {public_path}")
    print("\nAdd these to your .env file:")
    print(f"JWT_PRIVATE_KEY_PATH={private_path}")
    print(f"JWT_PUBLIC_KEY_PATH={public_path}")
    print("JWT_ALGORITHM=RS256")

if __name__ == "__main__":
    generate_keys()
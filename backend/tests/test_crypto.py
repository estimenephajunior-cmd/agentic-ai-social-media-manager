import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet
from config.settings import settings
from backend.security.crypto import encrypt_token, decrypt_token


class TokenEncryptionTests(unittest.TestCase):
    def test_key_is_required_and_ciphertext_is_not_treated_as_plaintext(self):
        with patch.object(settings, "token_encryption_key", None):
            with self.assertRaises(RuntimeError): encrypt_token("secret")
            with self.assertRaises(RuntimeError): decrypt_token("secret")
        key = Fernet.generate_key().decode()
        other = Fernet.generate_key().decode()
        with patch.object(settings, "token_encryption_key", key):
            encrypted = encrypt_token("secret")
            self.assertNotEqual(encrypted, "secret")
            self.assertEqual(decrypt_token(encrypted), "secret")
        with patch.object(settings, "token_encryption_key", other), patch.object(settings, "allow_legacy_plaintext_tokens", True):
            with self.assertRaises(RuntimeError): decrypt_token(encrypted)

    def test_plaintext_compatibility_requires_explicit_migration_flag(self):
        with patch.object(settings, "token_encryption_key", Fernet.generate_key().decode()):
            with patch.object(settings, "allow_legacy_plaintext_tokens", False):
                with self.assertRaises(RuntimeError): decrypt_token("legacy-secret")
            with patch.object(settings, "allow_legacy_plaintext_tokens", True):
                self.assertEqual(decrypt_token("legacy-secret"), "legacy-secret")


if __name__ == "__main__": unittest.main()

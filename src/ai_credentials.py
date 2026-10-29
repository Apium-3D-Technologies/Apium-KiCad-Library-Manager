"""OpenAI credentials, exclusively in an OS-backed credential store.

Call these methods from a worker: unlocking a desktop keychain can take time.
Never fall back to environment variables or a plaintext settings file.
"""

SERVICE = "ApiumLibraryManager/OpenAI"
ACCOUNT = "api-key"
SECURE_MODULES = ("keyring.backends.Windows", "keyring.backends.macOS",
                  "keyring.backends.SecretService", "keyring.backends.kwallet")


class CredentialError(ValueError):
    pass


class CredentialStore:
    def _backend(self):
        try:
            import keyring
            backend = keyring.get_keyring()
            candidates = getattr(backend, "backends", (backend,))
            for candidate in candidates:
                if type(candidate).__module__ in SECURE_MODULES and candidate.priority > 0:
                    return candidate
        except Exception:
            pass
        raise CredentialError("No secure operating-system credential store is available. Unlock or configure your system keychain.")

    def get(self):
        try:
            return self._backend().get_password(SERVICE, ACCOUNT) or ""
        except CredentialError:
            raise
        except Exception:
            raise CredentialError("Could not read the OpenAI API key from the system keychain.") from None

    def set(self, key):
        try:
            backend = self._backend()
            if key:
                backend.set_password(SERVICE, ACCOUNT, key)
            elif backend.get_password(SERVICE, ACCOUNT):
                backend.delete_password(SERVICE, ACCOUNT)
        except CredentialError:
            raise
        except Exception:
            raise CredentialError("Could not save the OpenAI API key in the system keychain.") from None

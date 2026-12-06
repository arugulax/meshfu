"""Secrets at rest. Channel keys and web hook secrets are stored encrypted with a key kept in a file beside the
database, readable only by the account that runs the program. Someone who copies the database alone learns no
keys; someone who copies the whole data folder does, so the folder itself must still be kept private."""
import os


class Vault:
    MARK = "enc:"

    def __init__(self, path):
        from cryptography.fernet import Fernet
        if path == ":memory:":
            self._f = Fernet(Fernet.generate_key())
            return
        if not os.path.isfile(path):
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(Fernet.generate_key())
        self._f = Fernet(open(path, "rb").read().strip())

    def seal(self, text):
        if text is None or text == "" or str(text).startswith(self.MARK):
            return text
        return self.MARK + self._f.encrypt(str(text).encode()).decode()

    def open(self, text):
        if not text or not str(text).startswith(self.MARK):
            return text                           # stored before encryption was switched on
        return self._f.decrypt(str(text)[len(self.MARK):].encode()).decode()

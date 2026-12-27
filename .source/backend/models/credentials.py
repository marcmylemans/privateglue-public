from backend.extensions import db
from backend.utils.encryption import fernet

# Association table for many-to-many relationship
device_credential_link = db.Table(
    "device_credential_link",
    db.Column("device_id", db.Integer, db.ForeignKey("device.id")),
    db.Column("credential_id", db.Integer, db.ForeignKey("credential.id")),
    # One link per pair, and a fast way from either side. Older databases get the same two
    # indexes in backend/utils/db_upgrade.py.
    db.Index("ux_device_credential_link", "device_id", "credential_id", unique=True),
    db.Index("ix_device_credential_link_credential", "credential_id"),
)

class Credential(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(255), nullable=False)
    username = db.Column(db.String(255), nullable=True)
    _password = db.Column("password", db.LargeBinary, nullable=False)
    notes = db.Column(db.Text, nullable=True)
    # Where the login is used (https://10.0.10.11:8006). Owned by the "address" feature.
    address = db.Column(db.String(500), nullable=True)
    # Goes up with every save from the form. See backend/utils/edit_state.py.
    revision = db.Column(db.Integer, nullable=False, default=0, server_default="0")

    # Relationship with devices (many-to-many)
    devices = db.relationship(
        "Device",
        secondary=device_credential_link,
        backref="credentials"
    )

    def __init__(self, title, username=None, password="", notes=None):
        self.title = title
        self.username = username
        self.password = password
        self.notes = notes

    @property
    def password(self):
        return self._password

    @password.setter
    def password(self, value):
        if isinstance(value, str):
            self._password = fernet.encrypt(value.encode())
        elif isinstance(value, bytes):
            self._password = fernet.encrypt(value)
        else:
            raise ValueError("Password must be a string or bytes")

    def read_password(self):
        """The password in plain text, or None when it can no longer be decrypted."""
        try:
            return fernet.decrypt(self._password).decode()
        except Exception:
            return None

    def get_decrypted_password(self):
        value = self.read_password()
        return "[Unable to decrypt]" if value is None else value

"""Operator-approved destinations and private, credential-free connection bookmarks."""

import asyncio
import hashlib
import ipaddress
import json
import os
import tempfile
import uuid
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .errors import AppError


class Destination(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,40}$")
    label: str = Field(min_length=1, max_length=80)
    host: str
    port: int = Field(ge=1, le=65535)
    service: str = Field(pattern=r"^[A-Za-z0-9_.$#-]{1,128}$")

    @field_validator("host")
    @classmethod
    def pinned_address(cls, value):
        # Literal IPs avoid DNS rebinding and ambiguous DSN/URL syntax.
        address = ipaddress.ip_address("127.0.0.1" if value == "localhost" else value)
        if address.is_unspecified or address.is_multicast or "%" in value:
            raise ValueError("Use an approved, concrete IP address.")
        return str(address)

    @field_validator("label")
    @classmethod
    def label_text(cls, value):
        value = value.strip()
        if not value or any(ord(c) < 32 for c in value):
            raise ValueError("Use a nonempty display label without control characters.")
        return value

    @property
    def fingerprint(self):
        return hashlib.sha256(json.dumps([self.host, self.port, self.service]).encode()).hexdigest()

    def public(self):
        return {"id": self.id, "label": self.label, "service": self.service}


class ProfileInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=80)
    destination_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,40}$")
    revision: int | None = Field(default=None, ge=1)

    _label = field_validator("label")(Destination.label_text.__func__)


class SavedProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(pattern=r"^[a-f0-9]{32}$")
    owner: str = Field(pattern=r"^[a-f0-9]{64}$")
    label: str = Field(min_length=1, max_length=80)
    destination_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,40}$")
    destination_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    revision: int = Field(ge=1)


def owner_key(session):
    return hashlib.sha256(
        json.dumps([session.destination.fingerprint, session.identity["username"]]).encode()
    ).hexdigest()


class ProfileStore:
    """One-worker, bounded atomic JSON storage; passwords/usernames are not fields."""

    def __init__(self, settings):
        self.destinations = {d.id: d for d in settings.approved_destinations}
        self.path = Path(settings.profile_store_path)
        self.lock = asyncio.Lock()
        self.profiles = {}
        if self.path.exists():
            try:
                if self.path.stat().st_size > 1_048_576:
                    raise ValueError()
                payload = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(payload, list) or len(payload) > 500:
                    raise ValueError()
                entries = [SavedProfile.model_validate(item) for item in payload]
                if len({p.id for p in entries}) != len(entries):
                    raise ValueError()
                self.profiles = {p.id: p for p in entries}
            except (ValueError, OSError):
                raise RuntimeError(
                    "The connection profile store is invalid or unreadable."
                ) from None

    def destination(self, identifier=None):
        identifier = identifier or next(iter(self.destinations))
        destination = self.destinations.get(identifier)
        if destination is None:
            raise AppError(
                422,
                "destination_not_allowed",
                "Select a destination approved by the server operator.",
            )
        return destination

    def available(self, profile):
        destination = self.destinations.get(profile.destination_id)
        return (
            destination is not None and destination.fingerprint == profile.destination_fingerprint
        )

    def public(self, profile):
        return {
            "id": profile.id,
            "label": profile.label,
            "destination_id": profile.destination_id,
            "revision": profile.revision,
            "available": self.available(profile),
        }

    def listing(self, session):
        owner = owner_key(session)
        return {
            "profiles": [self.public(p) for p in self.profiles.values() if p.owner == owner],
            "destinations": [d.public() for d in self.destinations.values()],
        }

    def get(self, session, profile_id):
        profile = self.profiles.get(profile_id)
        if not profile or profile.owner != owner_key(session):
            raise AppError(
                404, "profile_not_found", "This saved profile is not available to your account."
            )
        return profile

    def target(self, session, profile_id):
        profile = self.get(session, profile_id)
        if not self.available(profile):
            raise AppError(
                409,
                "profile_destination_changed",
                "This destination was removed or changed by the operator. "
                "Edit and review the profile first.",
            )
        return self.destination(profile.destination_id), self.public(profile)

    def _write(self, profiles):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(
            prefix="profiles-", suffix=".tmp", dir=self.path.parent
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump([p.model_dump() for p in profiles.values()], stream, ensure_ascii=True)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    async def persist(self, profiles):
        try:
            # Shield the atomic write: cancellation must not leave memory and disk divergent.
            task = asyncio.create_task(asyncio.to_thread(self._write, profiles))
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                await task
                self.profiles = profiles
                raise
        except OSError:
            raise AppError(
                503,
                "profile_storage_error",
                "The profile could not be saved. Check the server's profile storage permissions.",
            ) from None
        self.profiles = profiles

    async def save(self, session, body, profile_id=None):
        async with self.lock:
            owner = owner_key(session)
            destination = self.destination(body.destination_id)
            old = self.get(session, profile_id) if profile_id else None
            if old and body.revision != old.revision:
                raise AppError(
                    409,
                    "profile_changed",
                    "This profile changed in another tab. Refresh before editing.",
                )
            if not old and (
                len(self.profiles) >= 500
                or sum(p.owner == owner for p in self.profiles.values()) >= 20
            ):
                raise AppError(409, "profile_capacity", "The saved profile limit has been reached.")
            if any(
                p.owner == owner
                and p.id != profile_id
                and p.label.casefold() == body.label.casefold()
                for p in self.profiles.values()
            ):
                raise AppError(
                    409, "profile_label_exists", "Use a different name for this profile."
                )
            profile = SavedProfile(
                id=profile_id or uuid.uuid4().hex,
                owner=owner,
                label=body.label,
                destination_id=destination.id,
                destination_fingerprint=destination.fingerprint,
                revision=old.revision + 1 if old else 1,
            )
            await self.persist({**self.profiles, profile.id: profile})
            return self.public(profile)

    async def delete(self, session, profile_id, revision):
        async with self.lock:
            profile = self.get(session, profile_id)
            if profile.revision != revision:
                raise AppError(
                    409,
                    "profile_changed",
                    "This profile changed in another tab. Refresh before deleting.",
                )
            await self.persist(
                {key: value for key, value in self.profiles.items() if key != profile_id}
            )


def validate_destinations(value):
    destinations = [Destination.model_validate(item) for item in value]
    if (
        not destinations
        or len(destinations) > 20
        or len({d.id for d in destinations}) != len(destinations)
    ):
        raise ValueError("Configure 1 to 20 approved destinations with unique IDs.")
    return tuple(destinations)

"""Server-scoped secret interface. Credentials never form part of a wire model."""

import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from uuid import UUID

from pydantic import SecretStr

from seo_optimus_backend.identity.repository import AccessError, Repository
from seo_optimus_backend.identity.schemas import Permission


@dataclass(frozen=True, repr=False)
class SecretRef:
    workspace_id: UUID
    project_id: UUID
    id: UUID


class SecretStore(Protocol):
    async def resolve(self, repo: Repository, reference: SecretRef) -> SecretStr: ...


class LocalSecretStore:
    """Private local directory; production must inject a vault implementation.

    No creation/rotation API: integration setup owns that lifecycle. Every path
    component is opened relative to a verified directory without following links.
    """

    def __init__(self, root: Path) -> None:
        self.root = root

    async def resolve(self, repo: Repository, reference: SecretRef) -> SecretStr:
        if (
            repo.workspace_id != reference.workspace_id
            or repo.project_id != reference.project_id
        ):
            raise AccessError()
        project = repo.project(reference.project_id, Permission.EDIT)
        if project.workspace_id != reference.workspace_id:
            raise AccessError()
        descriptors: list[int] = []
        try:
            directory = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            descriptors.append(directory)
            for part in (str(reference.workspace_id), str(reference.project_id)):
                if stat.S_IMODE(os.fstat(directory).st_mode) != 0o700:
                    raise ValueError()
                directory = os.open(
                    part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory
                )
                descriptors.append(directory)
            if stat.S_IMODE(os.fstat(directory).st_mode) != 0o700:
                raise ValueError()
            descriptor = os.open(
                str(reference.id),
                os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                dir_fd=directory,
            )
            descriptors.append(descriptor)
            info = os.fstat(descriptor)
            if (
                not stat.S_ISREG(info.st_mode)
                or stat.S_IMODE(info.st_mode) != 0o600
                or not 0 < info.st_size <= 4096
            ):
                raise ValueError()
            value = os.read(descriptor, 4097)
            if not 0 < len(value) <= 4096:
                raise ValueError()
            return SecretStr(value.decode("utf-8"))
        except (OSError, ValueError, UnicodeError):
            raise AccessError("CREDENTIAL_UNAVAILABLE", 503) from None
        finally:
            for descriptor in reversed(descriptors):
                os.close(descriptor)

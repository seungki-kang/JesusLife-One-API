"""Opt-in encrypted snapshot backup. Owner comes only from common authentication."""
import base64
import binascii

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from .router import SafeValidationRoute

PREFIX = '/api/v1/mobile/neorang-narang'
MAX_ENVELOPE = 1_052_672


class BackupUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid', hide_input_in_errors=True)
    generation: int = Field(strict=True, ge=1)
    base_revision: int = Field(strict=True, ge=0)
    envelope: str = Field(min_length=38, max_length=MAX_ENVELOPE, pattern=r'^[A-Za-z0-9_-]+$')


class BackupRevoke(BaseModel):
    model_config = ConfigDict(extra='forbid', hide_input_in_errors=True)
    generation: int = Field(strict=True, ge=1)


def validate_envelope(value):
    try:
        raw = base64.b64decode(value + '=' * (-len(value) % 4), altchars=b'-_', validate=True)
        if len(raw) < 28 or base64.urlsafe_b64encode(raw).decode().rstrip('=') != value:
            raise ValueError()
    except (ValueError, binascii.Error):
        raise HTTPException(422, 'Invalid backup envelope') from None


def backup_router(authenticated_owner, store):
    routes = APIRouter(prefix=PREFIX, route_class=SafeValidationRoute)

    @routes.get('/backup-consent')
    def status(request: Request, response: Response):
        response.headers['Cache-Control'] = 'no-store'
        return store.status(authenticated_owner(request))

    @routes.post('/backup-consent')
    def grant(request: Request, response: Response):
        response.headers['Cache-Control'] = 'no-store'
        return store.grant(authenticated_owner(request))

    @routes.delete('/backup-consent')
    def revoke(request: Request, response: Response, command: BackupRevoke | None = None):
        owner = authenticated_owner(request)
        response.headers['Cache-Control'] = 'no-store'
        if getattr(store, 'requires_revoke_generation', False):
            if command is None:
                raise HTTPException(422, 'Consent generation required')
            return store.revoke(owner, generation=command.generation)
        if command is not None:
            raise HTTPException(422, 'Generation command unsupported by this backup profile')
        return store.revoke(owner)

    @routes.get('/record-backup')
    def load(request: Request, response: Response):
        response.headers['Cache-Control'] = 'no-store'
        return store.load(authenticated_owner(request))

    @routes.put('/record-backup')
    def save(command: BackupUpdate, request: Request, response: Response):
        owner = authenticated_owner(request)
        validate_envelope(command.envelope)
        response.headers['Cache-Control'] = 'no-store'
        return store.save(owner, command)

    return routes

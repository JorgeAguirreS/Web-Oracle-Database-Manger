from typing import Annotated

from fastapi import APIRouter, Path, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from .errors import AppError
from .profiles import ProfileInput
from .routes import BoundToken, LoginInput, session_payload, set_session_cookie
from .sql_routes import MutationToken

router = APIRouter(prefix="/api")
ProfileId = Annotated[str, Path(pattern=r"^[a-f0-9]{32}$")]


@router.get("/profiles")
async def profiles(request: Request, token: BoundToken):
    return request.app.state.profiles.listing(request.app.state.sessions.get(token))


@router.post("/profiles")
async def create_profile(body: ProfileInput, request: Request, token: MutationToken):
    return await request.app.state.profiles.save(request.app.state.sessions.get(token), body)


@router.put("/profiles/{profile_id}")
async def edit_profile(
    profile_id: ProfileId, body: ProfileInput, request: Request, token: MutationToken
):
    return await request.app.state.profiles.save(
        request.app.state.sessions.get(token), body, profile_id
    )


class DeleteProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)
    confirmed: bool = False


@router.delete("/profiles/{profile_id}")
async def delete_profile(
    profile_id: ProfileId, body: DeleteProfile, request: Request, token: MutationToken
):
    if not body.confirmed:
        raise AppError(409, "confirmation_required", "Confirm deletion of this saved profile.")
    await request.app.state.profiles.delete(
        request.app.state.sessions.get(token), profile_id, body.revision
    )
    return {"deleted": True}


class SwitchInput(LoginInput):
    profile_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    profile_revision: int | None = Field(default=None, ge=1)
    confirmed: bool = False


@router.post("/auth/switch")
async def switch(body: SwitchInput, request: Request, response: Response, token: MutationToken):
    if not body.confirmed:
        raise AppError(
            409, "confirmation_required", "Confirm replacing the current Oracle connection."
        )
    state = request.app.state
    state.limiter.check(request.client.host if request.client else "unknown")
    old = state.sessions.get(token)
    if body.profile_id:
        destination, profile = state.profiles.target(old, body.profile_id)
        if body.profile_revision != profile["revision"] or (
            body.destination_id and destination.id != body.destination_id
        ):
            raise AppError(
                409, "profile_changed", "The selected profile destination changed. Refresh first."
            )
    else:
        destination, profile = state.profiles.destination(body.destination_id), None
    session = await state.sessions.switch(
        token, body.username, body.password.get_secret_value(), destination, profile
    )
    set_session_cookie(response, state.settings, session)
    return session_payload(session)

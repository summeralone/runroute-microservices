from uuid import UUID

from fastapi import Depends

from services.common.api import INVITEE, ORGANIZER, User, internal, require, service_app
from services.common.db import documents, engine, save, seed
from services.common.models import Preferences

profiles = documents("profiles")


def seed_profiles():
    for key, name in ((ORGANIZER, "Организатор"), (INVITEE, "Участник")):
        seed(profiles, key, {"id": key, "displayName": name, "activity": "RUN", "active": True})


app = service_app("profile-service", seed_profiles)


@app.get("/api/v1/profiles/me")
def get_profile(actor: User):
    with engine.connect() as conn:
        return require(conn, profiles, actor[0])


@app.put("/api/v1/profiles/me")
def replace_profile(data: Preferences, actor: User):
    profile = {"id": actor[0], **data.model_dump()}
    with engine.begin() as conn:
        save(conn, profiles, actor[0], profile)
    return profile


@app.get("/internal/v1/profiles/{userId}", dependencies=[Depends(internal)])
def check_profile(userId: UUID):
    with engine.connect() as conn:
        return require(conn, profiles, userId)

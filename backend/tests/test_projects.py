"""Projects and project membership (ADR-0035): who sees what, who may manage whom, and the migration."""

import uuid

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.meeting import Meeting
from app.models.project import Project, ProjectMember
from app.core import rate_limit
from tests.meeting_helpers import _auth, _join, _signup as _plain_signup, _user_id, _workspace


def _signup(client: TestClient, name: str) -> dict:
    # Six people sign up in one test, which is more than the signup rate limit allows from one address.
    rate_limit.reset()

    return _plain_signup(client, name)


class Room:
    """A workspace with an owner, an admin, two plain members and a project that only `inside` is in."""

    def __init__(self, client: TestClient) -> None:
        self.client = client
        self.owner = _signup(client, "Owner")
        self.admin = _signup(client, "Admin")
        self.lead = _signup(client, "Lead")
        self.inside = _signup(client, "Inside")
        self.outside = _signup(client, "Outside")
        self.workspace = _workspace(client, self.owner)

        for person in (self.admin, self.lead, self.inside, self.outside):
            _join(client, self.workspace, person)

        response = client.patch(
            f"/workspaces/{self.workspace['id']}/members/{_user_id(self.admin)}/role",
            json={"role": "admin"},
            headers=_auth(self.owner),
        )
        assert response.status_code == 200, response.text

        self.project = self.create_project(
            "Apollo", lead=self.lead, members=[self.inside]
        )

    def create_project(self, name: str, lead: dict | None = None, members: list[dict] = (), by: dict | None = None) -> dict:
        response = self.client.post(
            f"/workspaces/{self.workspace['id']}/projects",
            json={
                "name": name,
                "lead_user_id": _user_id(lead) if lead else None,
                "member_user_ids": [_user_id(m) for m in members],
            },
            headers=_auth(by or self.owner),
        )
        assert response.status_code == 201, response.text

        return response.json()

    def meeting(self, host: dict, project: dict | None = None, **extra) -> dict:
        response = self.client.post(
            f"/projects/{(project or self.project)['id']}/meetings",
            json={"title": "Sync", **extra},
            headers=_auth(host),
        )
        assert response.status_code == 201, response.text

        return response.json()

    def get(self, who: dict, url: str):
        return self.client.get(url, headers=_auth(who))


@pytest.fixture()
def room(client: TestClient) -> Room:
    return Room(client)


def test_owner_and_admin_see_every_project_without_being_members(room: Room) -> None:
    for who in (room.owner, room.admin):
        listed = room.get(who, f"/workspaces/{room.workspace['id']}/projects").json()
        project = room.get(who, f"/projects/{room.project['id']}")

        assert [p["name"] for p in listed] == ["Apollo"]
        assert project.status_code == 200
        assert project.json()["my_role"] is None and project.json()["can_manage_members"] is True


def test_a_regular_member_sees_only_their_projects(room: Room) -> None:
    room.create_project("Secret", members=[room.lead])

    mine = room.get(room.inside, f"/workspaces/{room.workspace['id']}/projects").json()
    lead = room.get(room.lead, f"/workspaces/{room.workspace['id']}/projects").json()

    assert [p["name"] for p in mine] == ["Apollo"]
    assert sorted(p["name"] for p in lead) == ["Apollo", "Secret"]


def test_a_non_member_gets_404_not_403_everywhere(room: Room, client: TestClient) -> None:
    meeting = room.meeting(room.inside)
    project_url = f"/projects/{room.project['id']}"

    assert room.get(room.outside, project_url).status_code == 404
    assert room.get(room.outside, f"{project_url}/meetings").status_code == 404
    assert room.get(room.outside, f"{project_url}/members").status_code == 404
    assert client.post(f"{project_url}/meetings", json={"title": "x"}, headers=_auth(room.outside)).status_code == 404

    meeting_url = f"/meetings/{meeting['id']}"

    assert room.get(room.outside, meeting_url).status_code == 404
    assert room.get(room.outside, f"{meeting_url}/status").status_code == 404
    assert room.get(room.outside, f"{meeting_url}/tracks").status_code == 404
    assert client.post(f"{meeting_url}/join", json={}, headers=_auth(room.outside)).status_code == 404
    assert client.post(f"{meeting_url}/chunks/upload-url", json={
        "sequence": 0, "sha256": "a" * 64, "size_bytes": 1, "duration_sec": 1.0}, headers=_auth(room.outside)).status_code == 404
    assert client.post(f"{meeting_url}/audio/upload-url", json={"audio_format": "flac"}, headers=_auth(room.outside)).status_code == 404
    assert client.post(f"{meeting_url}/chunks/finish", json={"total_chunks": 1}, headers=_auth(room.outside)).status_code == 404


def test_a_user_from_another_workspace_gets_404_on_everything(room: Room, client: TestClient) -> None:
    stranger = _signup(client, "Stranger")
    _workspace(client, stranger)
    meeting = room.meeting(room.inside)

    assert room.get(stranger, f"/projects/{room.project['id']}").status_code == 404
    assert room.get(stranger, f"/projects/{room.project['id']}/meetings").status_code == 404
    assert room.get(stranger, f"/meetings/{meeting['id']}").status_code == 404
    assert room.get(stranger, f"/workspaces/{room.workspace['id']}/projects").status_code == 404
    assert client.post(
        f"/workspaces/{room.workspace['id']}/projects", json={"name": "Mine"}, headers=_auth(stranger)
    ).status_code == 404


def test_every_project_member_sees_all_the_projects_meetings(room: Room) -> None:
    meeting = room.meeting(room.lead)

    assert room.get(room.inside, f"/meetings/{meeting['id']}").status_code == 200
    assert [m["id"] for m in room.get(room.inside, f"/projects/{room.project['id']}/meetings").json()] == [meeting["id"]]


def test_only_owners_and_admins_create_rename_and_archive(room: Room, client: TestClient) -> None:
    url = f"/workspaces/{room.workspace['id']}/projects"
    project_url = f"/projects/{room.project['id']}"

    assert client.post(url, json={"name": "Nope"}, headers=_auth(room.lead)).status_code == 403
    assert client.patch(project_url, json={"name": "Renamed"}, headers=_auth(room.lead)).status_code == 403
    assert client.post(f"{project_url}/archive", headers=_auth(room.lead)).status_code == 403
    assert client.patch(project_url, json={"name": "Renamed"}, headers=_auth(room.admin)).json()["name"] == "Renamed"


def test_project_names_are_unique_in_a_workspace_ignoring_case(room: Room, client: TestClient) -> None:
    response = client.post(
        f"/workspaces/{room.workspace['id']}/projects", json={"name": "apollo"}, headers=_auth(room.owner)
    )

    assert response.status_code == 409


def test_a_lead_adds_changes_and_removes_members(room: Room, client: TestClient) -> None:
    url = f"/projects/{room.project['id']}/members"
    added = client.post(url, json={"user_id": _user_id(room.outside), "role": "member"}, headers=_auth(room.lead))

    assert added.status_code == 201, added.text
    assert room.get(room.outside, f"/projects/{room.project['id']}").status_code == 200

    changed = client.patch(f"{url}/{_user_id(room.outside)}", json={"role": "lead"}, headers=_auth(room.lead))
    assert changed.json()["role"] == "lead"

    assert client.delete(f"{url}/{_user_id(room.outside)}", headers=_auth(room.lead)).status_code == 204
    assert room.get(room.outside, f"/projects/{room.project['id']}").status_code == 404


def test_a_plain_member_cannot_manage_members(room: Room, client: TestClient) -> None:
    url = f"/projects/{room.project['id']}/members"

    assert client.post(url, json={"user_id": _user_id(room.outside), "role": "member"}, headers=_auth(room.inside)).status_code == 403
    assert client.delete(f"{url}/{_user_id(room.lead)}", headers=_auth(room.inside)).status_code == 403
    assert client.patch(f"{url}/{_user_id(room.lead)}", json={"role": "member"}, headers=_auth(room.inside)).status_code == 403


def test_someone_outside_the_workspace_cannot_be_added(room: Room, client: TestClient) -> None:
    stranger = _signup(client, "Stranger")
    response = client.post(
        f"/projects/{room.project['id']}/members",
        json={"user_id": _user_id(stranger), "role": "member"},
        headers=_auth(room.owner),
    )

    assert response.status_code == 422


def test_creating_a_project_with_someone_outside_the_workspace_fails(room: Room, client: TestClient) -> None:
    stranger = _signup(client, "Stranger")
    response = client.post(
        f"/workspaces/{room.workspace['id']}/projects",
        json={"name": "Odd", "member_user_ids": [_user_id(stranger)]},
        headers=_auth(room.owner),
    )

    assert response.status_code == 422


def test_the_database_itself_refuses_a_project_member_from_another_workspace(db: Session, room: Room) -> None:
    stranger = _signup(room.client, "Stranger")
    project = db.get(Project, uuid.UUID(room.project["id"]))
    db.add(
        ProjectMember(
            project_id=project.id, workspace_id=project.workspace_id, user_id=uuid.UUID(_user_id(stranger)), role="member"
        )
    )

    with pytest.raises(sa.exc.IntegrityError):
        db.flush()

    db.rollback()


def test_leaving_the_workspace_removes_project_memberships(room: Room, client: TestClient, db: Session) -> None:
    response = client.delete(
        f"/workspaces/{room.workspace['id']}/members/{_user_id(room.inside)}", headers=_auth(room.owner)
    )

    assert response.status_code == 204, response.text
    left = db.scalars(
        sa.select(ProjectMember).where(ProjectMember.user_id == uuid.UUID(_user_id(room.inside)))
    ).all()
    assert left == []


def test_removed_from_a_project_loses_access_but_the_meeting_stays(room: Room, client: TestClient, db: Session) -> None:
    meeting = room.meeting(room.inside)
    client.delete(f"/projects/{room.project['id']}/members/{_user_id(room.inside)}", headers=_auth(room.lead))

    assert room.get(room.inside, f"/meetings/{meeting['id']}").status_code == 404
    assert room.get(room.owner, f"/meetings/{meeting['id']}").status_code == 200
    assert db.get(Meeting, uuid.UUID(meeting["id"])) is not None


def test_only_project_members_can_attend(room: Room, client: TestClient) -> None:
    response = client.post(
        f"/projects/{room.project['id']}/meetings",
        json={"title": "Sync", "attendee_user_ids": [_user_id(room.outside)]},
        headers=_auth(room.lead),
    )

    assert response.status_code == 422 or response.status_code == 400, response.text

    # An admin who is not a member of the project is fine.
    ok = client.post(
        f"/projects/{room.project['id']}/meetings",
        json={"title": "Sync", "attendee_user_ids": [_user_id(room.admin)]},
        headers=_auth(room.lead),
    )

    assert ok.status_code == 201


def test_joining_fails_for_a_member_who_is_not_an_attendee_and_for_a_non_member(room: Room, client: TestClient) -> None:
    meeting = room.meeting(room.lead)

    # Can see the project but is not on the attendee list.
    assert client.post(f"/meetings/{meeting['id']}/join", json={}, headers=_auth(room.inside)).status_code == 403
    assert client.post(f"/meetings/{meeting['id']}/join", json={}, headers=_auth(room.outside)).status_code == 404


def test_an_archived_project_blocks_new_meetings_but_stays_viewable(room: Room, client: TestClient) -> None:
    meeting = room.meeting(room.lead)
    project_url = f"/projects/{room.project['id']}"

    assert client.post(f"{project_url}/archive", headers=_auth(room.owner)).status_code == 200
    assert client.post(f"{project_url}/meetings", json={"title": "New"}, headers=_auth(room.lead)).status_code == 409
    assert room.get(room.inside, f"/meetings/{meeting['id']}").status_code == 200
    assert room.get(room.inside, f"/workspaces/{room.workspace['id']}/projects").json() == []
    assert len(room.get(room.owner, f"/workspaces/{room.workspace['id']}/projects?include_archived=true").json()) == 1
    assert client.post(f"/meetings/{meeting['id']}/start", headers=_auth(room.lead)).status_code == 409

    assert client.post(f"{project_url}/unarchive", headers=_auth(room.owner)).json()["archived_at"] is None
    assert client.post(f"{project_url}/meetings", json={"title": "New"}, headers=_auth(room.lead)).status_code == 201


def test_the_old_workspace_endpoint_puts_the_meeting_in_general(room: Room, client: TestClient) -> None:
    response = client.post(
        f"/workspaces/{room.workspace['id']}/meetings", json={"title": "Old way"}, headers=_auth(room.owner)
    )

    assert response.status_code == 201, response.text
    assert response.json()["project_name"] == "General"

    # Everyone in the workspace was put in General, so a plain member sees it.
    assert room.get(room.outside, f"/meetings/{response.json()['id']}").status_code == 200


def test_the_migration_puts_existing_meetings_in_general_and_keeps_access(db: Session) -> None:
    import importlib.util
    from pathlib import Path

    path = next((Path(__file__).resolve().parents[1] / "alembic" / "versions").glob("d7f3b2a91c54_*.py"))
    spec = importlib.util.spec_from_file_location("projects_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    owner, member = uuid.uuid4(), uuid.uuid4()
    workspace = uuid.uuid4()
    meeting = uuid.uuid4()
    connection = db.connection()

    for user_id, name in ((owner, "O"), (member, "M")):
        connection.execute(
            sa.text("insert into users (id, email, display_name, enrollment_status) values (:id, :email, :name, 'not_started')"),
            {"id": user_id, "email": f"{user_id}@example.com", "name": name},
        )

    connection.execute(
        sa.text("insert into workspaces (id, name, owner_user_id, join_code, code_joining_enabled) values (:id, 'W', :o, :code, true)"),
        {"id": workspace, "o": owner, "code": uuid.uuid4().hex[:8]},
    )

    for user_id, role in ((owner, "owner"), (member, "member")):
        connection.execute(
            sa.text("insert into workspace_members (id, workspace_id, user_id, role, can_create_projects) values (:id, :w, :u, :r, false)"),
            {"id": uuid.uuid4(), "w": workspace, "u": user_id, "r": role},
        )

    # The state just before the migration: a meeting with no project. The column is required in the model, so
    # it is relaxed for this test only, inside the rolled-back transaction.
    connection.execute(sa.text("alter table meetings drop constraint meetings_project_id_workspace_id_fkey"))
    connection.execute(sa.text("alter table meetings alter column project_id drop not null"))
    connection.execute(
        sa.text("insert into meetings (id, workspace_id, title, host_user_id, status) values (:id, :w, 'Old', :h, 'done')"),
        {"id": meeting, "w": workspace, "h": owner},
    )

    migration.backfill_general_projects(connection)

    project_id = connection.execute(sa.text("select project_id from meetings where id = :id"), {"id": meeting}).scalar()
    name = connection.execute(sa.text("select name from projects where id = :id"), {"id": project_id}).scalar()
    members = dict(
        connection.execute(
            sa.text("select user_id, role::text from project_members where project_id = :id"), {"id": project_id}
        ).all()
    )

    assert name == "General"
    assert members == {owner: "lead", member: "member"}

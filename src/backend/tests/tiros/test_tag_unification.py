"""One tag list: persona tags (``/profiles/me/tags`` GET/PUT) and the V6
public tag endpoints (POST/DELETE) read and write the same tags; the public
tag rows used by group @Tiros mirror them."""

import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.content.profiles import PublicProfileTag
from tests.community.test_communities import authenticated_user

API = "/api/v1"


def _public(client: TestClient, headers: dict[str, str]) -> str:
    handle = "u" + uuid.uuid4().hex[:10]
    response = client.put(
        f"{API}/profiles/me/public",
        headers=headers,
        json={
            "handle": handle,
            "display_name": "同学",
            "visibility": "PUBLIC",
            "search_visible": True,
        },
    )
    assert response.status_code == 200, response.text
    return handle


def _texts(db: Session, user_id: uuid.UUID) -> set[str]:
    db.expire_all()
    return {
        row.text
        for row in db.exec(
            select(PublicProfileTag).where(PublicProfileTag.user_id == user_id)
        ).all()
    }


def test_persona_and_public_tags_are_one_list(client: TestClient, db: Session) -> None:
    user, headers = authenticated_user(client, db)
    handle = _public(client, headers)

    tags = client.get(f"{API}/profiles/me/tags", headers=headers).json()
    saved = client.put(
        f"{API}/profiles/me/tags",
        headers={**headers, "If-Match": f'"{tags["version"]}"'},
        json={"tags": ["UI/UX 设计", "React"], "featured": ["React"]},
    )
    assert saved.status_code == 200, saved.text
    assert _texts(db, user.id) == {"UI/UX 设计", "React"}
    shown = client.get(f"{API}/profiles/{handle}", headers=headers).json()["tags"]
    assert {tag["text"] for tag in shown} == {"UI/UX 设计", "React"}

    added = client.post(
        f"{API}/profiles/me/tags", headers=headers, json={"text": "摄影"}
    )
    assert added.status_code == 201, added.text
    again = client.post(
        f"{API}/profiles/me/tags", headers=headers, json={"text": "react"}
    )
    assert again.status_code == 201
    mine = client.get(f"{API}/profiles/me/tags", headers=headers).json()
    assert mine["tags"] == ["UI/UX 设计", "React", "摄影"]
    assert mine["featured"][0] == "React"

    react_id = next(
        row.id
        for row in db.exec(
            select(PublicProfileTag).where(
                PublicProfileTag.user_id == user.id,
                PublicProfileTag.normalized_tag == "react",
            )
        ).all()
    )
    assert (
        client.delete(f"{API}/profiles/me/tags/{react_id}", headers=headers).status_code
        == 204
    )
    mine = client.get(f"{API}/profiles/me/tags", headers=headers).json()
    assert mine["tags"] == ["UI/UX 设计", "摄影"]
    assert "React" not in mine["featured"]
    assert _texts(db, user.id) == {"UI/UX 设计", "摄影"}


def test_public_add_respects_persona_limits(client: TestClient, db: Session) -> None:
    _, headers = authenticated_user(client, db)
    _public(client, headers)
    for index in range(10):
        assert (
            client.post(
                f"{API}/profiles/me/tags",
                headers=headers,
                json={"text": f"标签{index}"},
            ).status_code
            == 201
        )
    full = client.post(
        f"{API}/profiles/me/tags", headers=headers, json={"text": "第十一个"}
    )
    assert full.status_code == 422
    too_long = client.post(
        f"{API}/profiles/me/tags", headers=headers, json={"text": "长" * 21}
    )
    assert too_long.status_code == 422

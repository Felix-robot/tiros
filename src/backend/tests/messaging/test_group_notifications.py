import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.agent.models import OutboxEvent
from app.billing.service import grant
from app.notifications.models import UserNotification
from app.worker import handle_outbox_event
from tests.messaging.test_messaging import messaging_fixture


def test_group_notifications_obey_membership_mute_blocks_and_preference(
    client: TestClient, db: Session,
) -> None:
    owner, member, outsider, community_id, room_id = messaging_fixture(client, db)
    # 免费群每天只能 @所有人 1 次（community/org.py）；这里要发好几次，先开社团版
    grant(db, plan="club", days=30, source="test", community_id=uuid.UUID(community_id))
    db.commit()
    member_id = client.get("/api/v1/users/me", headers=member).json()["id"]

    def send(content: str) -> list[UserNotification]:
        response = client.post(f"/api/v1/rooms/{room_id}/messages", headers=owner, json={
            "client_message_id": str(uuid.uuid4()), "content": content,
        })
        assert response.status_code == 201, response.text
        event = db.exec(select(OutboxEvent).where(
            OutboxEvent.aggregate_id == uuid.UUID(response.json()["id"]),
            OutboxEvent.event_type == "message.created",
        )).one()
        handle_outbox_event(db, event)
        handle_outbox_event(db, event)
        db.commit()
        return list(db.exec(select(UserNotification).where(UserNotification.event_id == event.id)).all())

    first = send("普通消息")
    assert len(first) == 1
    assert str(first[0].user_id) == member_id
    assert str(first[0].resource_id) == community_id
    assert len(client.get("/api/v1/notifications/me", headers=member).json()) == 1
    assert client.get("/api/v1/notifications/me", headers=outsider).json() == []
    assert client.get("/api/v1/notifications/me", headers=owner).json() == []

    setting_url = f"/api/v1/communities/{community_id}/settings/me"
    changed = client.patch(setting_url, headers={**member, "If-Match": "0"}, json={
        "mute_mode": "IMPORTANT", "nickname": "小明",
    })
    assert changed.status_code == 200, changed.text
    assert send("只是普通消息") == []
    assert len(send("@小明 请看一下")) == 1
    assert len(send("@所有人 请看一下")) == 1

    preference = client.put("/api/v1/notifications/preferences/message.created",
                            headers=member, json={"enabled": False})
    assert preference.status_code == 200, preference.text
    assert send("@所有人 偏好已关闭") == []
    assert client.put("/api/v1/notifications/preferences/message.created",
                      headers=member, json={"enabled": True}).status_code == 200
    assert client.patch(setting_url, headers={**member, "If-Match": "1"}, json={
        "mute_mode": "SILENT",
    }).status_code == 200
    assert send("@所有人 完全免打扰") == []

    assert client.patch(setting_url, headers={**member, "If-Match": "2"}, json={
        "mute_mode": "NONE",
    }).status_code == 200
    assert client.post("/api/v1/blocks", headers=member, json={
        "user_id": client.get("/api/v1/users/me", headers=owner).json()["id"],
    }).status_code == 204
    assert send("已屏蔽的发件人") == []


def test_group_notification_does_not_reach_former_member(
    client: TestClient, db: Session,
) -> None:
    owner, member, _, community_id, room_id = messaging_fixture(client, db)
    response = client.post(f"/api/v1/rooms/{room_id}/messages", headers=owner, json={
        "client_message_id": str(uuid.uuid4()), "content": "离群前的消息",
    })
    assert response.status_code == 201
    event = db.exec(select(OutboxEvent).where(
        OutboxEvent.aggregate_id == uuid.UUID(response.json()["id"]),
        OutboxEvent.event_type == "message.created",
    )).one()
    left = client.post(f"/api/v1/communities/{community_id}/members/me:leave", headers=member)
    assert left.status_code == 200 and left.json()["status"] == "LEFT"
    handle_outbox_event(db, event)
    db.commit()
    assert db.exec(select(UserNotification).where(UserNotification.event_id == event.id)).all() == []


def test_prior_group_notification_is_hidden_after_leave(
    client: TestClient, db: Session,
) -> None:
    owner, member, _, community_id, room_id = messaging_fixture(client, db)
    response = client.post(f"/api/v1/rooms/{room_id}/messages", headers=owner, json={
        "client_message_id": str(uuid.uuid4()), "content": "欢迎",
    })
    assert response.status_code == 201
    event = db.exec(select(OutboxEvent).where(
        OutboxEvent.aggregate_id == uuid.UUID(response.json()["id"]),
        OutboxEvent.event_type == "message.created",
    )).one()
    handle_outbox_event(db, event)
    db.commit()
    assert len(client.get("/api/v1/notifications/me", headers=member).json()) == 1
    assert client.post(f"/api/v1/communities/{community_id}/members/me:leave",
                       headers=member).status_code == 200
    assert client.get("/api/v1/notifications/me", headers=member).json() == []

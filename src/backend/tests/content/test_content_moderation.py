import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.agent.models import OutboxEvent
from app.notifications.models import UserNotification
from app.worker import handle_outbox_event
from tests.content.test_content_api import create_post, user_id


def test_post_report_requires_visibility_and_admin_resolution(
    client: TestClient, normal_user_token_headers: dict[str, str],
    superuser_token_headers: dict[str, str],
) -> None:
    post = create_post(client, normal_user_token_headers)
    post_id = str(post["id"])
    report_url = f"/api/v1/posts/{post_id}/reports"
    payload = {"reason_code": "SPAM", "details": "重复广告"}
    assert client.post(report_url, headers=normal_user_token_headers, json=payload).status_code == 400
    first = client.post(report_url, headers=superuser_token_headers, json=payload)
    assert first.status_code == 201
    assert client.post(report_url, headers=superuser_token_headers,
                       json=payload).json()["id"] == first.json()["id"]
    report_id = first.json()["id"]
    review_url = f"/api/v1/content-reports/{report_id}:resolve"
    assert client.get("/api/v1/content-reports", headers=normal_user_token_headers).status_code == 403
    assert client.post(review_url, headers=normal_user_token_headers,
                       json={"action": "HIDE"}).status_code == 403
    assert client.post(review_url, headers=superuser_token_headers,
                       json={"action": "HIDE"}).status_code == 428
    assert client.post(review_url, headers={**superuser_token_headers, "If-Match": '"2"'},
                       json={"action": "HIDE"}).status_code == 412
    resolved = client.post(review_url, headers={**superuser_token_headers, "If-Match": '"1"'},
                           json={"action": "HIDE"})
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "RESOLVED"
    assert client.get(f"/api/v1/posts/{post_id}", headers=normal_user_token_headers).status_code == 404
    assert client.post(review_url, headers={**superuser_token_headers, "If-Match": '"1"'},
                       json={"action": "HIDE"}).status_code == 412


def test_comment_report_hides_only_comment(
    client: TestClient, normal_user_token_headers: dict[str, str],
    superuser_token_headers: dict[str, str],
) -> None:
    post = create_post(client, normal_user_token_headers)
    post_id = str(post["id"])
    comment = client.post(f"/api/v1/posts/{post_id}/comments", headers=superuser_token_headers,
                          json={"client_comment_id": str(uuid.uuid4()), "body": "恶意评论"})
    assert comment.status_code == 201
    report = client.post(f"/api/v1/comments/{comment.json()['id']}/reports",
                         headers=normal_user_token_headers, json={"reason_code": "HARASSMENT"})
    assert report.status_code == 201
    resolved = client.post(f"/api/v1/content-reports/{report.json()['id']}:resolve",
                           headers={**superuser_token_headers, "If-Match": '"1"'},
                           json={"action": "HIDE"})
    assert resolved.status_code == 200
    assert client.get(f"/api/v1/posts/{post_id}", headers=normal_user_token_headers).status_code == 200
    assert client.get(f"/api/v1/posts/{post_id}/comments", headers=normal_user_token_headers).json() == []


def test_comment_notification_outbox_replay_and_preference(
    client: TestClient, db: Session, normal_user_token_headers: dict[str, str],
    superuser_token_headers: dict[str, str],
) -> None:
    post = create_post(client, normal_user_token_headers)
    post_id = uuid.UUID(str(post["id"]))
    author_id = user_id(client, normal_user_token_headers)
    sent = client.post(f"/api/v1/posts/{post_id}/comments", headers=superuser_token_headers,
                       json={"client_comment_id": str(uuid.uuid4()), "body": "讨论一下"})
    assert sent.status_code == 201
    comment_id = uuid.UUID(sent.json()["id"])
    event = db.exec(select(OutboxEvent).where(
        OutboxEvent.aggregate_type == "content_comment", OutboxEvent.aggregate_id == comment_id,
    )).one()
    handle_outbox_event(db, event)
    db.commit()
    handle_outbox_event(db, event)
    db.commit()
    rows = db.exec(select(UserNotification).where(
        UserNotification.event_id == event.id, UserNotification.user_id == author_id,
    )).all()
    assert len(rows) == 1 and rows[0].resource_id == post_id
    assert any(item["id"] == str(rows[0].id) for item in client.get(
        "/api/v1/notifications/me", headers=normal_user_token_headers).json())
    preference = client.put("/api/v1/notifications/preferences/post.commented",
                            headers=normal_user_token_headers, json={"enabled": False})
    assert preference.status_code == 200
    second = client.post(f"/api/v1/posts/{post_id}/comments", headers=superuser_token_headers,
                         json={"client_comment_id": str(uuid.uuid4()), "body": "第二条"})
    assert second.status_code == 201
    next_event = db.exec(select(OutboxEvent).where(
        OutboxEvent.aggregate_type == "content_comment",
        OutboxEvent.aggregate_id == uuid.UUID(second.json()["id"]),
    )).one()
    handle_outbox_event(db, next_event)
    db.commit()
    assert db.exec(select(UserNotification).where(
        UserNotification.event_id == next_event.id,
    )).all() == []

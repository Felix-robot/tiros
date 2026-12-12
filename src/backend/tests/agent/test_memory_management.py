from fastapi.testclient import TestClient


def test_user_memory_add_correct_revoke_requires_confirmation_and_ownership(
    client: TestClient,
    normal_user_token_headers: dict[str, str],
    superuser_token_headers: dict[str, str],
) -> None:
    baseline = {item["id"] for item in client.get(
        "/api/v1/agent/memories", headers=normal_user_token_headers
    ).json()}
    created = client.post("/api/v1/agent/memory-proposals", headers=normal_user_token_headers,
                          json={"memory_type": "SEMANTIC", "content": {"text": "周三下午有课"},
                                "source_type": "USER_IMPORT"})
    assert created.status_code == 201, created.text
    proposal_id = created.json()["id"]
    assert {item["id"] for item in client.get(
        "/api/v1/agent/memories", headers=normal_user_token_headers
    ).json()} == baseline
    assert proposal_id not in {item["id"] for item in client.get(
        "/api/v1/agent/memory-proposals", headers=superuser_token_headers
    ).json()}
    assert client.post(f"/api/v1/agent/memory-proposals/{proposal_id}:approve",
                       headers=superuser_token_headers).status_code == 404

    approved = client.post(f"/api/v1/agent/memory-proposals/{proposal_id}:approve",
                           headers=normal_user_token_headers)
    assert approved.status_code == 200, approved.text
    memories = client.get("/api/v1/agent/memories", headers=normal_user_token_headers).json()
    added = [item for item in memories if item["id"] not in baseline]
    assert len(added) == 1 and added[0]["content"] == {"text": "周三下午有课"}
    old_id = added[0]["id"]
    second = client.post("/api/v1/agent/memory-proposals", headers=normal_user_token_headers,
                         json={"memory_type": "SEMANTIC", "content": {"text": "喜欢羽毛球"},
                               "source_type": "USER"})
    assert second.status_code == 201
    assert second.json()["conflict_memory_ids"] == []
    assert client.post(f"/api/v1/agent/memory-proposals/{second.json()['id']}:approve",
                       headers=normal_user_token_headers).status_code == 200
    second_id = next(item["id"] for item in client.get(
        "/api/v1/agent/memories", headers=normal_user_token_headers
    ).json() if item["content"] == {"text": "喜欢羽毛球"})
    assert client.post(f"/api/v1/agent/memories/{old_id}:correct",
                       headers=superuser_token_headers,
                       json={"content": {"text": "周四下午有课"}}).status_code == 404

    corrected = client.post(f"/api/v1/agent/memories/{old_id}:correct",
                            headers=normal_user_token_headers,
                            json={"content": {"text": "周四下午有课"}})
    assert corrected.status_code == 201, corrected.text
    assert corrected.json()["conflict_memory_ids"] == [old_id]
    assert old_id in {item["id"] for item in client.get(
        "/api/v1/agent/memories", headers=normal_user_token_headers
    ).json()}
    assert client.post(f"/api/v1/agent/memory-proposals/{corrected.json()['id']}:approve",
                       headers=normal_user_token_headers).status_code == 200
    memories = client.get("/api/v1/agent/memories", headers=normal_user_token_headers).json()
    added = [item for item in memories if item["id"] not in baseline]
    assert len(added) == 2
    assert any(item["id"] == second_id and item["content"] == {"text": "喜欢羽毛球"} for item in added)
    new_id = next(item["id"] for item in added if item["content"] == {"text": "周四下午有课"})
    assert client.post(f"/api/v1/agent/memories/{new_id}:revoke",
                       headers=superuser_token_headers).status_code == 404
    assert client.post(f"/api/v1/agent/memories/{new_id}:revoke",
                       headers=normal_user_token_headers).status_code == 200
    assert client.post(f"/api/v1/agent/memories/{second_id}:revoke",
                       headers=normal_user_token_headers).status_code == 200
    assert {item["id"] for item in client.get(
        "/api/v1/agent/memories", headers=normal_user_token_headers
    ).json()} == baseline

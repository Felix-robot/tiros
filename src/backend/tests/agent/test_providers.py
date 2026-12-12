from types import SimpleNamespace
from typing import Any, cast

import pytest

from app.agent.providers import FakeLLMProvider, OpenAIProvider
from app.agent.schemas import FinalDecision, ToolCallDecision


@pytest.mark.parametrize("content", ["你好", "您好！", "谢谢。", "Hello", "你是谁？"])
def test_fake_provider_answers_casual_messages_without_tools(content: str) -> None:
    decision = FakeLLMProvider().decide(
        messages=[{"role": "user", "content": content}],
        tools=[],
        checkpoint={},
    )

    assert isinstance(decision, FinalDecision)


def test_fake_provider_respects_server_inferred_request_mode() -> None:
    messages = [{"role": "user", "content": "帮我找一位产品经理"}]

    chat_decision = FakeLLMProvider().decide(
        messages=messages, tools=[], checkpoint={"mode": "CHAT"}
    )
    request_decision = FakeLLMProvider().decide(
        messages=messages, tools=[], checkpoint={"mode": "CREATE_REQUEST"}
    )

    assert isinstance(chat_decision, FinalDecision)
    assert isinstance(request_decision, ToolCallDecision)
    assert request_decision.tool_name == "create_request_draft"


def test_openai_prompt_uses_platform_approval_as_only_confirmation() -> None:
    captured: dict[str, Any] = {}

    class FakeCompletions:
        def create(self, **kwargs: Any) -> Any:
            captured.update(kwargs)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(tool_calls=None, content="done")
                    )
                ]
            )

    provider = OpenAIProvider(api_key="test", model="test-model")
    cast(Any, provider)._client = SimpleNamespace(
        chat=SimpleNamespace(completions=FakeCompletions())
    )

    decision = provider.decide(
        messages=[{"role": "user", "content": "创建需求并发布"}],
        tools=[],
        checkpoint={
            "mode": "CREATE_REQUEST",
            "last_tool_result": {
                "code": "REQUEST_DRAFT_CREATED",
                "data": {"request_id": "request-id", "version": 1},
            }
        },
    )

    assert isinstance(decision, FinalDecision)
    system_prompt = captured["messages"][0]["content"]
    assert "CHAT 模式不得创建或发布需求" in system_prompt
    assert "问候、感谢、闲聊和信息不足的表达应直接自然回复，不得调用工具" in system_prompt
    assert "平台审批界面是唯一的执行确认入口" in system_prompt
    assert "不要在自然语言回复中再次询问确认" in system_prompt

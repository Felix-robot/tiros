# ruff: noqa: T201  (CLI script prints its report)
"""Live integration check for Tiros web research and profile insights.

Runs the real Agent flow against real services on a throwaway SQLite file:
Bocha search -> page fetch -> LLM report with citations -> card, then a
follow-up question (must not be charged), then profile insight generation.

    cd backend
    LLM_PROVIDER=openai LLM_API_KEY=... LLM_BASE_URL=... LLM_MODEL=... \\
    WEB_SEARCH_PROVIDER=bocha BOCHA_API_KEY=... \\
    uv run python scripts/tiros_live_check.py ["你的问题"]

Exit code 0 = every check passed. Nothing is written outside the temp DB.
"""

import os
import sys
import tempfile
import time
import uuid

_db = os.path.join(tempfile.mkdtemp(prefix="tiros-live-"), "live.db")
os.environ["DATABASE_URL"] = f"sqlite:///{_db}"
os.environ.setdefault("WEB_FETCH_ENABLED", "true")

from sqlmodel import Session, SQLModel, select  # noqa: E402

from app.agent.models import AgentMessage, AgentSession, AgentStep  # noqa: E402
from app.agent.schemas import AgentRunCreate  # noqa: E402
from app.agent.service import AgentService  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.db import engine  # noqa: E402
from app.models import User  # noqa: E402
from app.research.models import WebSearchUsage  # noqa: E402

failures: list[str] = []


def check(ok: bool, label: str) -> None:
    print(("  ✓ " if ok else "  ✗ ") + label)
    if not ok:
        failures.append(label)


def ask(service: AgentService, user: User, session_id: uuid.UUID | None, text: str):
    agent_session = (
        service.create_session(user_id=user.id, title="live")
        if session_id is None
        else service.session.get(AgentSession, session_id)
    )
    payload = AgentRunCreate.model_validate(
        {"message": {"client_message_id": str(uuid.uuid4()), "content": text}}
    )
    run = service.create_run(
        agent_session=agent_session, user_id=user.id, payload=payload
    )
    started = time.monotonic()
    run = service.process_run(run.id)
    return agent_session.id, run, time.monotonic() - started


def main() -> int:
    question = (
        sys.argv[1] if len(sys.argv) > 1 else "帮我查一下2026年大学生创业补贴政策"
    )
    print(
        f"LLM={settings.LLM_PROVIDER}/{settings.LLM_MODEL} search={settings.WEB_SEARCH_PROVIDER}"
    )
    dry = os.environ.get("TIROS_LIVE_DRY") == "1"  # plumbing check with fakes
    if not dry and (
        settings.LLM_PROVIDER != "openai" or settings.WEB_SEARCH_PROVIDER != "bocha"
    ):
        print("需要 LLM_PROVIDER=openai 和 WEB_SEARCH_PROVIDER=bocha")
        return 2
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        user = User(
            email=f"live-{uuid.uuid4().hex[:8]}@example.com", hashed_password="x"
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        service = AgentService(db)

        print(f"\n1) 检索：{question}")
        session_id, run, seconds = ask(service, user, None, question)
        print(
            f"   状态 {run.status}，用时 {seconds:.1f}s，模型调用 {run.model_calls} 次"
        )
        check(run.status == "COMPLETED", "运行完成")
        check(seconds <= 60, "快速模式耗时在 60 秒内（目标 20–30 秒）")
        stages = [
            step.payload.get("stage")
            for step in db.exec(
                select(AgentStep).where(
                    AgentStep.run_id == run.id,
                    AgentStep.event_type == "agent.research.progress",
                )
            ).all()
        ]
        check(
            stages == ["UNDERSTANDING", "SEARCHING", "ORGANIZING"], f"三步进度 {stages}"
        )
        reply = db.exec(
            select(AgentMessage)
            .where(
                AgentMessage.session_id == session_id, AgentMessage.role == "assistant"
            )
            .order_by(AgentMessage.seq.desc())  # type: ignore[attr-defined]
        ).first()
        card = (reply.content_json or {}) if reply else {}
        print(
            f"   卡片状态 {card.get('status')}，来源 {len(card.get('sources') or [])} 条"
        )
        for source in (card.get("sources") or [])[:5]:
            print(
                f"     [{source.get('n')}] {source.get('title')} — {source.get('url')}"
            )
        print("   报告前 400 字：\n" + str(card.get("report") or "")[:400])
        check(card.get("type") == "web_research", "结果卡片已写入对话记录")
        check(card.get("status") in {"completed", "partial"}, "检索有结果")
        check(bool(card.get("cited")), "正文带 [n] 引用且能对上来源")
        charged = len(
            db.exec(
                select(WebSearchUsage).where(WebSearchUsage.user_id == user.id)
            ).all()
        )
        check(charged == 1, f"扣次 1 次（实际 {charged}）")

        print("\n2) 追问（不应再检索、不扣次）")
        _, follow, seconds = ask(
            service, user, session_id, "第一条来源里最关键的一点是什么？"
        )
        charged_after = len(
            db.exec(
                select(WebSearchUsage).where(WebSearchUsage.user_id == user.id)
            ).all()
        )
        print(f"   状态 {follow.status}，用时 {seconds:.1f}s")
        check(follow.status == "COMPLETED", "追问完成")
        check(charged_after == 1, f"追问不扣次（累计 {charged_after}）")

        print("\n3) 画像归纳（真实模型）")
        from app.persona.insights import build_generator

        samples = [
            (1, "s1", "我在做一个校园二手交易小程序，想先把需求验证做扎实"),
            (2, "s1", "我把用户访谈拆成了三步：招募、提纲、复盘，每一步都列了检查点"),
            (3, "s2", "最近一直在看 AI 应用开发的案例，想把推荐功能做进小程序"),
            (4, "s2", "能不能帮我核对一下这份访谈提纲的每个问题有没有引导性"),
            (5, "s3", "我又研究了两个用大模型做校园服务的产品，记了对比表"),
            (6, "s3", "下周想试试三个不同的推广方案，先小范围测一下"),
        ]
        items = build_generator().generate(messages=samples, existing=[], exclusions=[])
        for item in items:
            print(f"     {item.category}: {item.text}  证据 {item.evidence}")
        check(0 < len(items) <= 6, "生成 1–6 条")
        check(all(len(item.text) <= 20 for item in items), "每条 ≤20 字")
    print(
        "\n"
        + ("全部通过" if not failures else f"未通过 {len(failures)} 项：{failures}")
    )
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())

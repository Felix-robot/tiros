"""Content moderation on every write path, in one place: a ``before_flush``
listener checks the user-written text fields of new or changed rows (posts,
comments, group and direct messages, public profile, group name/description,
group announcements, team cards). Block raises ContentBlocked (400) out of
``session.commit()``; Review rows are written after the commit.

Tiro's own messages (kind other than USER) are not sent.
Off (CONTENT_MODERATION=off) costs one settings check per flush.
"""

from __future__ import annotations

from sqlalchemy import event, inspect
from sqlmodel import Session

from app.community.models import Community
from app.community.org_models import CommunityAnnouncement, TeamCard
from app.compliance import moderation
from app.content.models import Comment, Post
from app.content.profiles import PublicProfile
from app.messaging.models import CommunityMessage, DirectMessage

# model -> (kind, text fields, author attribute)
WATCHED: dict[type, tuple[str, tuple[str, ...], str]] = {
    Post: ("post", ("body",), "author_id"),
    Comment: ("comment", ("body",), "author_id"),
    CommunityMessage: ("message", ("content",), "sender_id"),
    DirectMessage: ("dm", ("content",), "sender_id"),
    PublicProfile: ("profile", ("display_name", "headline", "bio", "institution"), "user_id"),
    Community: ("group", ("name", "description"), "owner_id"),
    CommunityAnnouncement: ("announcement", ("text",), "updated_by"),
    TeamCard: ("team_card", ("skills", "looking_for", "note"), "user_id"),
}


def kind_is_message(obj: object) -> bool:
    return isinstance(obj, CommunityMessage | DirectMessage)


def _changed_text(obj: object, fields: tuple[str, ...], new: bool) -> list[str]:
    if new:
        return [str(getattr(obj, f, "") or "") for f in fields]
    state = inspect(obj)
    out: list[str] = []
    for f in fields:
        if f in state.attrs and state.attrs[f].history.has_changes():
            out.append(str(getattr(obj, f, "") or ""))
    return out


@event.listens_for(Session, "before_flush")
def _moderate_before_flush(session, _flush_context, _instances) -> None:  # noqa: ANN001
    if not moderation.enabled():
        return
    for obj, new in [(o, True) for o in session.new] + [(o, False) for o in session.dirty]:
        spec = WATCHED.get(type(obj))
        if spec is None:
            continue
        if kind_is_message(obj) and getattr(obj, "kind", "USER") not in ("USER", None):
            continue  # Tiro / system messages
        if getattr(obj, "status", "") in ("DELETED",) or getattr(obj, "deleted_at", None):
            continue
        kind, fields, author = spec
        parts = _changed_text(obj, fields, new)
        if not any(p.strip() for p in parts):
            continue
        if kind == "profile" and getattr(obj, "display_name", "") == "已注销用户":
            continue
        # session=None: Review flags are written by the listener below.
        verdict = moderation.check_texts(
            None, parts, kind=kind, user_id=getattr(obj, author, None),
            ref_id=getattr(obj, "id", None),
        )
        if verdict.suggestion == "Review":
            session.info.setdefault("moderation_review", []).append(
                (kind, getattr(obj, author, None), getattr(obj, "id", None),
                 "\n".join(parts), verdict.label)
            )


@event.listens_for(Session, "after_commit")
def _write_review_flags(session) -> None:  # noqa: ANN001
    pending = session.info.pop("moderation_review", None)
    if not pending:
        return
    from app.compliance.models import ModerationFlag

    try:
        with Session(session.get_bind()) as own:
            for kind, user_id, ref_id, text, label in pending:
                own.add(ModerationFlag(kind=kind, user_id=user_id,
                                       ref_id=str(ref_id) if ref_id else None,
                                       excerpt=text[:500], label=label[:64]))
            own.commit()
    except Exception:  # pragma: no cover
        moderation.logger.exception("moderation flags not saved")


@event.listens_for(Session, "after_rollback")
def _drop_review_flags(session) -> None:  # noqa: ANN001
    session.info.pop("moderation_review", None)

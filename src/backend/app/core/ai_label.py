"""Implicit AI label (《人工智能生成合成内容标识办法》, 2025-09-01): responses that carry
AI-generated text (Tiro chat, group @Tiro results, brief drafts) get ``X-AI-Generated: 1``.
Visible labels are in the UI; stored Tiro output carries ``content_json.ai_generated``."""

from fastapi import Depends, Response

AI_HEADER = "X-AI-Generated"


def mark_ai_generated(response: Response) -> None:
    response.headers[AI_HEADER] = "1"


AI_GENERATED = [Depends(mark_ai_generated)]

# Stickers: notes for the chat UI

- `catalog.ts`: packs, message builders, `bigEmojiCount`.
- `api.ts`: 「我的收藏」 (`useMyStickers`, `uploadSticker` with progress, `saveSticker`, `deleteSticker`).
- `StickerPanel.tsx`: the composer panel (😊 in `Composer`, prop `panel`): Tiro / 表情 / 我的收藏. A sticker sends on
  tap; an emoji goes into the text field (1–3 emoji alone are then sent as `big_emoji`).
- `StickerView.tsx`: `stickerOf`, `StickerPic`, `BigEmoji` for bubbles. Used by `screens/msgs/chat.tsx` (group + DM);
  stickers go through the same pending path as text (keyed by `client_message_id`). Long-press a user sticker or a
  chat picture → 收藏 / 添加到表情.

## Message format (groups and direct messages)

| What                | `content` (plain-text fallback) | `content_json`                                       |
| ------------------- | ------------------------------- | ---------------------------------------------------- |
| Built-in sticker    | `[收到]` (the label)            | `{"type":"sticker","pack":"tiro"\|"emoji","id":"…"}` |
| User sticker        | `[贴纸]`                        | `{"type":"sticker","media_id":"<uuid>"}`             |
| 1-3 emoji shown big | the emoji themselves            | `{"type":"big_emoji"}`                               |
- Use `builtinStickerMessage()`, `userStickerMessage()` and `bigEmojiCount()` from `catalog.ts`.
- The server checks everything: unknown built-in ids → 422. `media_id` must be your own sticker or one you saved
  (`STICKER_NOT_FOUND`, 404). `big_emoji` on other text → 422 `BIG_EMOJI_INVALID`. A sticker message's text is at
  most 32 characters.
- Sticker messages cannot be edited (409). Editing a big-emoji message into ordinary text drops the marker.
- Lists and previews can keep showing `content`. Render the sticker when `content_json.type == "sticker"`.
- Big emoji: show the Fluent picture large (72 CSS px), or `animated` (Noto) when there is one.

## Saved stickers API (`/api/v1/stickers`)

- `GET /me`: your stickers in order (`id, media_id, position, mime_type, size_bytes, mine, created_at`).
  Load the picture from `/media/<media_id>`; it may be animated WebP, so don't use `?w=`.
- `POST /me {media_id}`: save a sticker or picture you can see (long-press → 添加到表情). A sticker is shared
  as is. A picture becomes your own 240 px copy. Already saved → 409 `STICKER_EXISTS`.
- `POST /me/upload`: send the raw file as the request body with its own `Content-Type`.
  - Pictures: GIF / WebP / PNG / JPEG, up to 2 MB.
  - Videos: MP4 / MOV / WebM, up to 10 MB. Only the first 3 s are used (`STICKER_VIDEO_MAX_SECONDS`), at 12 fps,
    with no sound.
  - Returns `{sticker, notice}`. Show `notice` when present (e.g. 「视频超过 3 秒，已截取前 3 秒做成表情」).
  - Errors carry a Chinese `message`; show it as is.
- `DELETE /me/{id}`, `PUT /me/order {sticker_ids: [...all ids in the new order]}`.
- Limit: from the plan (`billing/plans.py`, `user_limits().stickers`; free = `STICKER_MAX_PER_USER`, 300). Over it →
  409 `STICKER_LIMIT`. `GET /me` sends the cap in the `X-Sticker-Limit` header.
- Who can see a user sticker: the owner, anyone who saved it, and anyone who can read a message it was sent in.

## Assets

- `assets/fluent/<codepoint>.webp`: Fluent Emoji 3D (MIT), 128 px, static. This is the default emoji set.
- `assets/noto/<codepoint>.webp`: Noto Animated Emoji (CC BY 4.0), 72 px, 8 fps.
- `assets/tiro/<id>.webp`: the 12 Tiro stickers, drawn by the mascot renderer, 240 px animated WebP, each ≤ 80 KB.
  No caption in the picture: the name shows only under the cell in the picker (and as alt / aria text).
- Rebuild: `~/work/tiros/dev/stickers/build_emoji.py` (emoji). Tiro: `node render/samples.mjs <frames>` then
  `tiro_pack.py <frames>` (also writes `sheets/tiro.png` and `sheets/tiro_all_preview.gif`).
- Every file is a hashed Vite asset and is never inlined (`vite.config.ts`). It goes to the COS bucket with the
  build and is downloaded only when shown.
- Attribution is in `public/vendor/LICENSES.txt` (Settings → 开源许可).

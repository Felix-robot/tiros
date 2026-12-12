import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useEffect, useState } from "react"
import { MediaService, PublicProfilesService, type PublicProfileUpsert } from "@/client"
import { AuthorizedImage } from "./AuthorizedImage"
import { uploadImage } from "./mediaClient"

export function PublicProfileEditor({ owner }: { owner: string }) {
  const cache = useQueryClient()
  const [handle, setHandle] = useState("")
  const [name, setName] = useState("")
  const [bio, setBio] = useState("")
  const [institution, setInstitution] = useState("")
  const [visible, setVisible] = useState(false)
  const [searchable, setSearchable] = useState(false)
  const [recommendVisible, setRecommendVisible] = useState(false)
  const [repliesVisible, setRepliesVisible] = useState(false)
  const [newTag, setNewTag] = useState("")
  const [problem, setProblem] = useState("")
  const profile = useQuery({
    queryKey: ["public-profile", owner],
    queryFn: async () => {
      const result = await PublicProfilesService.profilesGetMyPublicProfile<false>()
      if (result.error) {
        const status = (result.error as { response?: { status?: number } }).response?.status
        if (status === 404) return null
        throw new Error("Profile unavailable")
      }
      if (!result.data) throw new Error("Profile unavailable")
      return result.data
    },
  })
  useEffect(() => {
    if (!profile.data) return
    setHandle(profile.data.handle)
    setName(profile.data.display_name)
    setBio(profile.data.bio)
    setInstitution(profile.data.institution)
    setVisible(profile.data.visibility === "PUBLIC")
    setSearchable(profile.data.search_visible)
    setRecommendVisible(profile.data.recommend_visible)
    setRepliesVisible(profile.data.reply_history_visible)
  }, [profile.data])
  const save = useMutation({
    mutationFn: async () => {
      const body: PublicProfileUpsert = {
        handle: handle.trim().toLowerCase(), display_name: name.trim(), bio: bio.trim(),
        institution: institution.trim(),
        visibility: visible ? "PUBLIC" : "PRIVATE", search_visible: visible && searchable,
        recommend_visible: visible && searchable && recommendVisible,
        reply_history_visible: visible && repliesVisible,
      }
      return PublicProfilesService.profilesPutMyPublicProfile({
        headers: profile.data ? { "If-Match": String(profile.data.version) } : undefined,
        body,
      })
    },
    onSuccess: async () => { setProblem(""); await cache.invalidateQueries({ queryKey: ["public-profile", owner] }) },
    onError: () => setProblem("保存失败：请检查 handle 是否已被使用，或刷新页面后重试。"),
  })
  const addTag = useMutation({
    mutationFn: async () => PublicProfilesService.profilesAddMyPublicTag({ body: { text: newTag.trim() } }),
    onSuccess: async () => { setNewTag(""); setProblem(""); await cache.invalidateQueries({ queryKey: ["public-profile", owner] }) },
    onError: () => setProblem("标签保存失败，请重试。"),
  })
  const upload = useMutation({
    mutationFn: async ({ file, role }: { file: File; role: "AVATAR" | "COVER" }) => {
      if (!profile.data) throw Error("Create a profile first")
      const mediaId = await uploadImage(file, role === "AVATAR" ? "PROFILE_AVATAR" : "PROFILE_COVER")
      try {
        await MediaService.bindProfileMedia({
          headers: { "If-Match": String(profile.data.version) },
          body: { media_id: mediaId, role },
        })
      } catch (error) {
        await MediaService.discardMedia({ path: { media_id: mediaId } }).catch(() => {})
        throw error
      }
    },
    onSuccess: async () => { setProblem(""); await cache.invalidateQueries({ queryKey: ["public-profile", owner] }) },
    onError: () => setProblem("图片上传失败，请刷新资料后重试。"),
  })
  async function removeTag(id: string) {
    try {
      await PublicProfilesService.profilesRemoveMyPublicTag({ path: { tag_id: id } })
      await cache.invalidateQueries({ queryKey: ["public-profile", owner] })
    } catch { setProblem("删除标签失败，请重试。") }
  }
  return <div className="public-profile-editor">
    <h2>公开主页</h2>
    <p>只显示你在这里主动填写并公开的内容。Agent 记忆不会自动公开。</p>
    {profile.isLoading && <p>正在读取资料…</p>}
    {profile.isError && <p className="problem">资料读取失败，请刷新重试。</p>}
    {!profile.isLoading && !profile.isError && <>
      {profile.data && <div className="public-profile-media">
        <label>头像 {profile.data.avatar_media_id && <AuthorizedImage id={profile.data.avatar_media_id} alt="公开头像" />}
          <input type="file" accept="image/png,image/jpeg,image/webp" disabled={upload.isPending}
            onChange={(event) => { const file = event.target.files?.[0]; if (file) upload.mutate({ file, role: "AVATAR" }); event.target.value = "" }} />
        </label>
        <label>封面 {profile.data.cover_media_id && <AuthorizedImage id={profile.data.cover_media_id} alt="公开封面" />}
          <input type="file" accept="image/png,image/jpeg,image/webp" disabled={upload.isPending}
            onChange={(event) => { const file = event.target.files?.[0]; if (file) upload.mutate({ file, role: "COVER" }); event.target.value = "" }} />
        </label>
      </div>}
      <form onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
        <label className="field-label">主页 handle
          <input value={handle} onChange={(e) => setHandle(e.target.value)} placeholder="例如 alice_dev" minLength={3} maxLength={32} required />
        </label>
        <label className="field-label">展示名称
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={80} required />
        </label>
        <label className="field-label">公开简介
          <textarea value={bio} onChange={(e) => setBio(e.target.value)} maxLength={1000} />
        </label>
        <label className="field-label">学校或机构（自填，未经认证）
          <input value={institution} onChange={(e) => setInstitution(e.target.value)} maxLength={120} />
        </label>
        <label className="field-label public-profile-check"><input type="checkbox" checked={visible} onChange={(e) => setVisible(e.target.checked)} />公开我的主页</label>
        <label className="field-label public-profile-check"><input type="checkbox" checked={searchable} disabled={!visible} onChange={(e) => setSearchable(e.target.checked)} />允许通过名字或 handle 搜到我</label>
        <label className="field-label public-profile-check"><input type="checkbox" checked={recommendVisible && searchable} disabled={!visible || !searchable} onChange={(e) => setRecommendVisible(e.target.checked)} />允许在群内 @Tiros 找人结果中推荐我</label>
        <label className="field-label public-profile-check"><input type="checkbox" checked={repliesVisible} disabled={!visible} onChange={(e) => setRepliesVisible(e.target.checked)} />公开我在可见帖子下的回复历史</label>
        <button className="primary" disabled={save.isPending}>保存公开资料</button>
      </form>
      {profile.data && <div className="public-profile-tags">
        <h3>公开标签</h3>
        <div>{profile.data.tags.map((tag) => <button key={tag.id} onClick={() => removeTag(tag.id)} title="移除标签">{tag.text} ×</button>)}</div>
        <form onSubmit={(e) => { e.preventDefault(); if (newTag.trim()) addTag.mutate() }}>
          <input aria-label="新标签" value={newTag} onChange={(e) => setNewTag(e.target.value)} maxLength={40} placeholder="添加一个公开标签" />
          <button type="submit" disabled={!newTag.trim() || addTag.isPending}>添加</button>
        </form>
      </div>}
    </>}
    {problem && <p className="problem" role="alert">{problem}</p>}
  </div>
}

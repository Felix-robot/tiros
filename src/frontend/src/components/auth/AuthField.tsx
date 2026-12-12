import { useState } from "react"

interface AuthFieldProps {
  label: string
  type?: "text" | "email" | "password"
  value: string
  onChange: (value: string) => void
  placeholder?: string
  autoComplete?: string
  testId?: string
}

export function AuthField({
  label,
  type = "text",
  value,
  onChange,
  placeholder,
  autoComplete,
  testId,
}: AuthFieldProps) {
  const [shown, setShown] = useState(false)
  const secret = type === "password"
  return (
    <label className="ti-auth-field">
      <span>{label}</span>
      <div className="ti-auth-input">
        <input
          data-testid={testId}
          type={secret && !shown ? "password" : secret ? "text" : type}
          value={value}
          placeholder={placeholder}
          autoComplete={autoComplete}
          onChange={(event) => onChange(event.target.value)}
        />
        {secret && (
          <button type="button" onClick={() => setShown(!shown)}>
            {shown ? "隐藏" : "显示"}
          </button>
        )}
      </div>
    </label>
  )
}

const MESSAGES: Record<string, string> = {
  "Incorrect email or password": "邮箱或密码不对",
  "Inactive user": "这个账号已注销或停用",
  "The user with this email already exists in the system": "这个邮箱已经注册过了，直接登录就行",
  "The user with this email already exists in the system.": "这个邮箱已经注册过了，直接登录就行",
  "User with this email already exists": "这个邮箱已经注册过了，直接登录就行",
  "Invalid token": "重置链接无效或已过期，请重新申请",
}

export function authErrorText(error: unknown): string {
  const response = (error as { response?: { status?: number; data?: unknown } })
    ?.response
  if (!response) return "网络连接失败，请稍后再试"
  const data = response.data as { detail?: unknown; title?: string } | undefined
  const detail = data?.detail
  if (typeof detail === "string") return MESSAGES[detail] ?? detail
  if (Array.isArray(detail)) return "填写的内容格式不对，请检查一下"
  if (response.status === 429) return "操作太频繁了，请稍等一会儿再试"
  return "出错了，请稍后再试"
}

export const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

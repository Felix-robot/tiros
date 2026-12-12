import "@/components/auth/auth.css"

interface AuthLayoutProps {
  children: React.ReactNode
}

export function AuthLayout({ children }: AuthLayoutProps) {
  return (
    <div className="ti-auth-stage">
      <main className="ti-auth">
        <div className="ti-auth-brand">
          <img src="/assets/images/tiro.webp" alt="" />
          <h1>Tiros</h1>
          <p>你的 Tiro：帮你找到想一起做事的人</p>
        </div>
        {children}
        <p className="ti-auth-foot">内测版 · 遇到问题请直接告诉邀请你的人</p>
      </main>
    </div>
  )
}

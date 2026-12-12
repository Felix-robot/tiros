import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useNavigate } from "@tanstack/react-router"

import {
  type Body_login_login_access_token as AccessToken,
  LoginService,
  type UserPublic,
  type UserRegister,
  UsersService,
} from "@/client"

import { clearPersisted } from "@/lib/persist"
import { isLoggedIn } from "./session"

const useAuth = () => {
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  const { data: user } = useQuery<UserPublic | null, Error>({
    queryKey: ["currentUser"],
    queryFn: async () => (await UsersService.readUserMe()).data,
    enabled: isLoggedIn(),
  })

  const login = async (data: AccessToken) => {
    const response = await LoginService.loginAccessToken({
      body: data,
    })
    localStorage.setItem("access_token", response.data.access_token)
    queryClient.removeQueries({ queryKey: ["currentUser"] })
  }

  // 注册成功后直接登录进入，不再让用户回登录页重输一遍。
  const signUpMutation = useMutation({
    mutationFn: async (data: UserRegister) => {
      await UsersService.registerUser({ body: data })
      await login({ username: data.email, password: data.password })
    },
    onSuccess: () => {
      navigate({ to: "/" })
    },
  })

  const loginMutation = useMutation({
    mutationFn: login,
    onSuccess: () => {
      navigate({ to: "/" })
    },
  })

  const logout = () => {
    localStorage.removeItem("access_token")
    clearPersisted()
    navigate({ to: "/login" })
  }

  return {
    signUpMutation,
    loginMutation,
    logout,
    user,
  }
}

export { isLoggedIn }
export default useAuth

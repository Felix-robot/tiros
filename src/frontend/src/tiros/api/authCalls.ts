/* The few calls the signed-out pages make (sign-in, sign-up, codes, password reset, public config), written the
   way client/sdk.gen.ts writes them but without importing it: the generated SDK is ~32 KB compressed, which on a
   slow link to the Hong Kong server is seconds before the welcome or sign-in page can appear. Keep in step with
   sdk.gen.ts if these endpoints change. */
import { urlSearchParamsBodySerializer } from "@/client/client"
import { client } from "@/client/client.gen"
import type { Options } from "@/client/sdk.gen"
import type {
  loginLoginAccessTokenData,
  loginLoginAccessTokenErrors,
  loginLoginAccessTokenResponses,
  loginRequestEmailCodeData,
  loginRequestEmailCodeErrors,
  loginRequestEmailCodeResponses,
  loginResetPasswordData,
  loginResetPasswordErrors,
  loginResetPasswordResponses,
  loginResetPasswordWithCodeData,
  loginResetPasswordWithCodeErrors,
  loginResetPasswordWithCodeResponses,
  usersRegisterUserData,
  usersRegisterUserErrors,
  usersRegisterUserResponses,
  utilsPublicConfigData,
  utilsPublicConfigResponses,
} from "@/client/types.gen"

const json = { "Content-Type": "application/json" }

export const LoginService = {
  loginAccessToken<ThrowOnError extends boolean = true>(
    options: Options<loginLoginAccessTokenData, ThrowOnError>,
  ) {
    return (options.client ?? client).post<
      loginLoginAccessTokenResponses,
      loginLoginAccessTokenErrors,
      ThrowOnError
    >({
      ...urlSearchParamsBodySerializer,
      responseType: "json",
      url: "/api/v1/login/access-token",
      ...options,
      headers: {
        "Content-Type": "application/x-www-form-urlencoded",
        ...options.headers,
      },
    })
  },
  requestEmailCode<ThrowOnError extends boolean = true>(
    options: Options<loginRequestEmailCodeData, ThrowOnError>,
  ) {
    return (options.client ?? client).post<
      loginRequestEmailCodeResponses,
      loginRequestEmailCodeErrors,
      ThrowOnError
    >({
      responseType: "json",
      url: "/api/v1/email-code",
      ...options,
      headers: { ...json, ...options.headers },
    })
  },
  resetPasswordWithCode<ThrowOnError extends boolean = true>(
    options: Options<loginResetPasswordWithCodeData, ThrowOnError>,
  ) {
    return (options.client ?? client).post<
      loginResetPasswordWithCodeResponses,
      loginResetPasswordWithCodeErrors,
      ThrowOnError
    >({
      responseType: "json",
      url: "/api/v1/password-reset/code",
      ...options,
      headers: { ...json, ...options.headers },
    })
  },
  resetPassword<ThrowOnError extends boolean = true>(
    options: Options<loginResetPasswordData, ThrowOnError>,
  ) {
    return (options.client ?? client).post<
      loginResetPasswordResponses,
      loginResetPasswordErrors,
      ThrowOnError
    >({
      responseType: "json",
      url: "/api/v1/reset-password/",
      ...options,
      headers: { ...json, ...options.headers },
    })
  },
}

export const UsersService = {
  registerUser<ThrowOnError extends boolean = true>(
    options: Options<usersRegisterUserData, ThrowOnError>,
  ) {
    return (options.client ?? client).post<
      usersRegisterUserResponses,
      usersRegisterUserErrors,
      ThrowOnError
    >({
      responseType: "json",
      url: "/api/v1/users/signup",
      ...options,
      headers: { ...json, ...options.headers },
    })
  },
}

export const UtilsService = {
  publicConfig<ThrowOnError extends boolean = true>(
    options?: Options<utilsPublicConfigData, ThrowOnError>,
  ) {
    return (options?.client ?? client).get<
      utilsPublicConfigResponses,
      unknown,
      ThrowOnError
    >({
      responseType: "json",
      url: "/api/v1/utils/public-config",
      ...options,
    })
  },
}

/* 「使用 Google 账号登录」: the Google ID token, plus the sign-up consents when a first sign-in creates the
   account (backend POST /login/google). needs_consent: no account yet, ask for consent and send again. */
export type GoogleLoginBody = {
  credential: string
  terms_version?: string
  cross_border_consent?: boolean
}
export type GoogleLoginResult = {
  access_token: string | null
  needs_consent: boolean
  created: boolean
  email: string | null
  name: string | null
}

export function loginWithGoogle(body: GoogleLoginBody) {
  return client.post<{ 200: GoogleLoginResult }, unknown, true>({
    responseType: "json",
    url: "/api/v1/login/google",
    body,
    headers: json,
    throwOnError: true,
  })
}

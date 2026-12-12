/* Whether this browser holds a sign-in token. Kept apart from useAuth.ts so the routes can check it without
   loading the generated API client. */
export const isLoggedIn = () => localStorage.getItem("access_token") !== null

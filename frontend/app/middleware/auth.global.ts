// Every page except /login needs a signed-in planner (session cookie checked by the backend).
export default defineNuxtRouteMiddleware(async (to) => {
  const { whoAmI } = useKenari();
  const me = await whoAmI();
  if (!me && to.path !== "/login") return navigateTo("/login");
  if (me && to.path === "/login") return navigateTo("/");
});

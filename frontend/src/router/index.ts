import { createRouter, createWebHistory } from "vue-router";
import { useAuthStore } from "../stores/auth";

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    {
      path: "/",
      redirect: "/feed",
    },
    {
      path: "/feed",
      name: "feed",
      component: () => import("../views/FeedView.vue"),
      meta: { requiresAuth: false },
    },
    {
      path: "/search",
      name: "search",
      component: () => import("../views/SearchView.vue"),
      meta: { requiresAuth: false },
    },
    {
      path: "/map",
      name: "map",
      component: () => import("../views/MapView.vue"),
      meta: { requiresAuth: false },
    },
    {
      path: "/profile/:username?",
      name: "profile",
      component: () => import("../views/ProfileView.vue"),
      meta: { requiresAuth: true },
    },
    {
      path: "/auth",
      name: "auth",
      component: () => import("../views/AuthView.vue"),
      meta: { requiresAuth: false },
    },
    {
      path: "/post/:id",
      name: "post",
      component: () => import("../views/PostView.vue"),
      meta: { requiresAuth: false },
    },
  ],
});

// Навигационный guard для проверки авторизации
router.beforeEach((to, from, next) => {
  const authStore = useAuthStore();

  // Если пользователь авторизован и пытается зайти на /auth, редиректим на профиль
  if (to.name === "auth" && authStore.isAuthenticated) {
    // Предполагается, что у authStore есть информация о текущем пользователе
    const username = authStore.user?.username || "me"; // Используйте реальный username или заглушку
    next({ name: "profile", params: { username } });
  }
  // Если маршрут требует авторизации и пользователь не авторизован, редиректим на /auth
  else if (to.meta.requiresAuth && !authStore.isAuthenticated) {
    next("/auth");
  }
  // В остальных случаях продолжаем навигацию
  else {
    next();
  }
});

export default router;

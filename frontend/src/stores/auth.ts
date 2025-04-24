import { defineStore } from "pinia";
import axios from "axios";
import { ref } from "vue";
import { showToast } from "../utils/toast";
import { API_URL } from "@/config";
import type { Post } from "./post";

export interface User {
  id: string;
  username: string;
  email: string;
  avatar_url?: string;
  bio?: string;
  posts: Post[];
  created_at: string;
}

export const useAuthStore = defineStore("auth", () => {
  const user = ref<User | null>(null);
  const isAuthenticated = ref(false);
  const users = ref<User[]>([]);
  const isLoading = ref(false);
  const error = ref<string | null>(null);

  // async function fetchUsers() {
  //   isLoading.value = true;
  //   error.value = null;
  //   try {
  //     const response = await axios.get("/data/users.json");
  //     users.value = response.data.users.items || [];

  //     // Если есть только базовый список, пробуем загрузить детальную информацию
  //     for (let i = 0; i < users.value.length; i++) {
  //       try {
  //         const detailResponse = await axios.get(`/data/users/${users.value[i].id}.json`);
  //         users.value[i] = { ...users.value[i], ...detailResponse.data };
  //       } catch {
  //         // Если детальной информации нет, оставляем базовую
  //         console.log(`Detailed info not found for user ${users.value[i].id}`);
  //       }
  //     }
  //   } catch (err) {
  //     error.value = "Ошибка при загрузке пользователей";
  //     console.error("Error fetching users:", err);
  //     users.value = []; // Инициализируем пустым массивом в случае ошибки
  //   } finally {
  //     isLoading.value = false;
  //   }
  // }

  //Получить текущего пользователя. /users/me

  async function getCurrentUser() {
    isLoading.value = true;

    const token = localStorage.getItem("token");
    if (!token) {
      isLoading.value = false;
      return null;
    }

    try {
      const response = await fetch(API_URL + "/api/v1/auth/users/me", {
        method: "GET",
        headers: {
          Authorization: `Bearer ${token}`,
        },
      });

      if (!response.ok) {
        throw new Error("Ошибка получения данных пользователя");
      }

      if (response.status !== 200) {
        return null;
      }

      const data = await response.json();
      user.value = data;
      isAuthenticated.value = true;
    } catch (error) {
      showToast("Ошибка получения данных пользователя", "error");
    } finally {
      isLoading.value = false;
    }
  }

  async function login(email: string, password: string) {
    const formData = new FormData();
    formData.append("username", email);
    formData.append("password", password);

    const response = await fetch(API_URL + "/api/v1/auth/login", {
      method: "POST",
      body: formData,
    });

    if (!response.ok) {
      throw new Error("Ошибка входа: неверный логин или пароль");
      return false;
    }

    if (response.status != 200) {
      showToast("Неверный логин или пароль", "error");
      return false;
    }

    isAuthenticated.value = true;
    showToast("Успешный вход", "success");

    const data = await response.json();
    await localStorage.setItem("token", data.access_token);

    await getCurrentUser(); // Получаем текущего пользователя после успешного входа
    return true;
  }

  async function register(username: string, email: string, password: string) {
    try {
      if (users.value?.some((u) => u.email === email || u.username === username)) {
        throw new Error("Пользователь с таким email или именем уже существует");
      }

      const newUser: User = {
        id: String(Date.now()),
        username,
        email,
        avatar: `https://api.dicebear.com/7.x/avatars/svg?seed=${username}`,
        bio: "Привет! Я новый пользователь PhotoStream.",
        joinDate: new Date().toISOString().split("T")[0],
        followers: 0,
        following: 0,
        stats: {
          totalLikes: 0,
          totalComments: 0,
          totalViews: 0,
        },
        preferences: {
          emailNotifications: true,
          pushNotifications: true,
          language: "ru",
          theme: "auto",
        },
      };

      users.value?.push(newUser);
      user.value = newUser;
      isAuthenticated.value = true;
      showToast("Регистрация успешна", "success");
      return true;
    } catch (error) {
      showToast("Ошибка регистрации", "error");
      return false;
    }
  }

  function logout() {
    user.value = null;
    isAuthenticated.value = false;
    showToast("Выход выполнен", "info");
  }

  function getUserByUsername(username: string): User | undefined {
    if (!users.value || users.value.length === 0) {
      return undefined;
    }
    return users.value.find((u) => u.username === username);
  }

  return {
    user,
    users,
    isAuthenticated,
    isLoading,
    error,
    login,
    register,
    logout,
    getUserByUsername,
    getCurrentUser,
  };
});

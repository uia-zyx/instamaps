import { defineStore } from "pinia";
import { ref, type Ref } from "vue";
import axios, { AxiosError } from "axios";
import { API_URL } from "@/config";

export interface ImagePost {
  id: string;
  thumb_url: string;
  preview_url: string;
  full_url: string;
}
export type StatusPost = "draft" | "published" | "archived";
export type LocationPost = {
  type: "Point";
  coordinates: [number, number];
};
export interface Post {
  id: number;

  title: string;
  status: StatusPost;
  description?: string;
  images: ImagePost[];
  author: {
    username: string;
    avatar_url?: string;
  };
  place_name?: string;
  location?: LocationPost;
  views: number;
  is_edited: boolean;
  likes_count: number;
  category: string;
  tags?: string[];
  comments: Array<{
    id: string;
    userId: string;
    user: string;
    text: string;
    createdAt: string;
  }>;
  created_at: string;
}
export interface PostResponse {
  posts: Post[];
  total_count: number;
  total_pages: number;
}
// Типизация для фильтров
export interface PostFilters {
  title?: string;
  status?: "draft" | "published" | "archived";
  category_id?: number;
  author_id?: number;
  tag_ids?: number[];
  bbox?: [number, number, number, number]; // [min_lon, min_lat, max_lon, max_lat]
  polygon_wkt?: string;
  offset?: number;
  limit?: number;
}

export const usePostStore = defineStore("post", () => {
  const posts = ref<Post[]>([]);

  const isLoading = ref(false);
  const error = ref<string | null>(null);
  const totalCount: Ref<number> = ref(0);
  const totalPages: Ref<number> = ref(0);

  async function fetchPostUpdate(
    post: {
      id: number;
      title?: string;
      location?: LocationPost;
      description?: LocationPost;
    },
    currentPost: Post
  ) {
    error.value = null;
    try {
      const response = await axios.put(`${API_URL}/api/v1/posts/${post.id}`, post);
      const updatedPost = response.data || null;

      if (updatedPost) {
        currentPost = updatedPost;
        posts.value = posts.value.map((p) => (p.id === post.id ? updatedPost : p));
        return updatedPost;
      }
    } catch (err) {
      error.value = "Ошибка при обновлении поста";
      console.error("Error updating post:", err);
      return null;
    } finally {
    }
  }

  async function fetchPosts(filters: PostFilters = {}): Promise<void> {
    isLoading.value = true;
    error.value = null;

    try {
      // Формирование query-параметров
      const params: Record<string, any> = {
        title: filters.title,
        status: filters.status,
        category_id: filters.category_id,
        author_id: filters.author_id,
        tag_ids: filters.tag_ids, // Автоматически сериализуется как tag_ids[]=1&tag_ids[]=2
        polygon_wkt: filters.polygon_wkt,
        offset: filters.offset ?? 0,
        limit: filters.limit ?? 20,
      };

      // Обработка bbox
      if (filters.bbox) {
        if (filters.bbox.length !== 4) {
          throw new Error(
            "bbox должен содержать ровно 4 координаты: min_lon,min_lat,max_lon,max_lat"
          );
        }
        params.bbox = filters.bbox.join(",");
      }

      // Выполнение запроса
      const response = await axios.get<PostResponse>(`${API_URL}/api/v1/posts`, {
        params,
        paramsSerializer: (params) => {
          // Кастомная сериализация для корректной обработки массивов
          const searchParams = new URLSearchParams();
          for (const [key, value] of Object.entries(params)) {
            if (Array.isArray(value)) {
              value.forEach((item) => searchParams.append(`${key}[]`, item.toString()));
            } else if (value !== undefined && value !== null) {
              searchParams.append(key, value.toString());
            }
          }
          return searchParams.toString();
        },
      });

      // Обновление реактивных переменных
      posts.value = response.data.posts || [];
      totalCount.value = response.data.total_count || 0;
      totalPages.value = response.data.total_pages || 0;
    } catch (err) {
      const axiosError = err as AxiosError;
      error.value = axiosError.response?.data?.detail || "Ошибка при загрузке постов";
      console.error("Error fetching posts:", axiosError);
      posts.value = [];
      totalCount.value = 0;
      totalPages.value = 0;
    } finally {
      isLoading.value = false;
    }
  }

  async function fetchPostById(id: string) {
    isLoading.value = true;
    error.value = null;

    try {
      try {
        const response = await axios.get(`${API_URL}/api/v1/posts/${id}`);
        const post = response.data as Post;
        if (!post) {
          error.value = "app.postNotFound";
          throw new Error("Post not found");
        }
        return post;
      } catch {
        error.value = "app.postNotFound";
        throw new Error("Post not found");
      }
    } catch (err) {
      const axiosError = err as AxiosError;
      error.value = axiosError.response?.data?.detail || "Ошибка при загрузке поста";
      console.error("Error fetching post by ID:", axiosError);
    } finally {
      isLoading.value = false;
    }
  }

  async function toggleLike(postId: string, userId: string) {
    const post = getPostById(postId);
    if (!post) return;

     
  }

  function isLiked(postId: string, userId: string) {
    const post = getPostById(postId);
    return false;
  }

  function getPostById(id: string) {
    return false
  }

  return {
    posts,
 
    isLoading,
    error,
    fetchPosts,
    fetchPostById,
    toggleLike,
    isLiked,
    getPostById,
    fetchPostUpdate,
    totalCount,
    totalPages,
  };
});

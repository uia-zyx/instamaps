<template>
  <div class="post-card" v-if="post">
    <div class="post-header">
      <RouterLink
        :to="{ name: 'profile', params: { username: post.author.username } }"
        class="user-info"
        v-if="post.author"
      >
        <img
          v-if="post.author.avatar_url"
          :src="post.author.avatar_url"
          :alt="post.author.username"
          class="user-avatar"
        />
        <div v-else class="avatar-placeholder" :title="post.author.username">
          {{ post.author.username.charAt(0).toUpperCase() }}
        </div>
        <span class="username">{{ post.author.username }}</span>
      </RouterLink>
    </div>

    <div class="images-container" :class="`image-count-${post.images?.length || 0}`">
      <PostImage
        v-for="image in post.images"
        :key="image.id"
        :alt="post.title || ''"
        :src="image.preview_url"
        :preview_url="image.preview_url"
        :full_url="image.full_url"
        :thumb_url="image.thumb_url"
      />
    </div>
    <div v-if="!post.images?.length" class="no-image-placeholder">Нет изображения</div>
    
    <div class="post-content">
      <h3>{{ post.title }}</h3>
      <p class="description">{{ post.description }}</p>

      <div class="tags" v-if="post.tags && post.tags.length">
        <VaChip v-for="tag in post.tags" :key="tag" color="primary" class="tag" size="small">
          #{{ tag }}
        </VaChip>
      </div>

      <div class="post-meta">
        <div class="meta-item">
          <VaIcon name="calendar_today" size="small" />
          <span>{{ formatDate(post.created_at) }}</span>
        </div>
        <div class="meta-item" v-if="post.location">
          <VaIcon name="location_on" size="small" />
          <span>{{ formatCoordinates(post.location.coordinates) }}</span>
        </div>
 
        <div class="meta-item">
          <VaIcon name="visibility" size="small" />
          <span>{{ post.views }}  </span>
        </div>
         
      </div>

      <div class="post-actions">
        <button class="action-button like-button" @click="handleLike" :class="{ liked: isLiked }">
          <VaIcon
            :name="isLiked ? 'favorite' : 'favorite_border'"
            :color="isLiked ? 'danger' : ''"
            class="like-icon"
          />
          <span class="like-count">{{ post.likes_count }}</span>
        </button>
        <button class="action-button" @click="handleComment">
          <VaIcon name="comment" />
          <span>{{ post.comments?.length || 0 }}</span>
        </button>
        <RouterLink :to="{ name: 'post', params: { id: post.id } }" class="action-button">
          <VaIcon name="open_in_new" />
          <span>{{ $t("app.open") }}</span>
        </RouterLink>
      </div>
    </div>

    <div v-if="showComments && post" class="comments-section">
      <div v-for="comment in post.comments" :key="comment.id" class="comment">
        <div class="comment-header">
          <span class="comment-user">{{ comment.user }}</span>
          <span class="comment-date">{{ formatDate(comment.createdAt) }}</span>
        </div>
        <p class="comment-text">{{ comment.text }}</p>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { VaIcon, VaChip } from "vuestic-ui";
import { useAuthStore } from "../stores/auth";
import { usePostStore } from "../stores/post";
import { showToast } from "../utils/toast";
import PostImage from "./post/PostImage.vue";
import type { Post } from "../stores/post";

const authStore = useAuthStore();
const postStore = usePostStore();

const props = defineProps<{
  post: Post;
}>();

const showComments = ref(false);
const isAnimating = ref(false);

const isLiked = computed(() => {
  if (!authStore.user) return false;
  return postStore.isLiked(props.post.id, authStore.user.id);
});

async function handleLike() {
  if (!authStore.isAuthenticated || !authStore.user) {
    showToast("Войдите, чтобы поставить лайк", "info");
    return;
  }

  if (isAnimating.value) return;

  isAnimating.value = true;
  try {
    await postStore.toggleLike(props.post.id, authStore.user.id);
  } catch (error) {
    showToast("Не удалось обновить лайк", "error");
  } finally {
    isAnimating.value = false;
  }
}

function handleComment() {
  showComments.value = !showComments.value;
}

function formatDate(dateString: string): string {
  try {
    const date = new Date(dateString);
    if (isNaN(date.getTime())) {
      throw new Error("Invalid date");
    }
    return new Intl.DateTimeFormat("ru-RU", {
      year: "numeric",
      month: "long",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      timeZone: "UTC",
    }).format(date);
  } catch (error) {
    return "Неверный формат даты";
  }
}

function formatCoordinates(coordinates: [number, number]): string {
  if (!coordinates) return "";
  const [lat, lng] = coordinates;
  return `${lat.toFixed(4)}, ${lng.toFixed(4)}`;
}
</script>

<style scoped lang="scss">
.post-card {
  background: var(--white-transparent);
  border-radius: 12px;
  padding: 16px;
  margin-bottom: 24px;
  box-shadow: var(--shadow);
  width: 100%;
  max-width: 600px;
}

.images-container {
  display: grid;
  gap: 8px;
  margin-bottom: 12px;
  width: 100%;
  overflow: hidden;
  border-radius: 12px;

  &.image-count-1 {
    grid-template-columns: 1fr;
    .post-image-container {
      height: 400px;
    }
  }

  &.image-count-2 {
    grid-template-columns: repeat(2, 1fr);
    .post-image-container {
      height: 300px;
    }
  }

  &.image-count-3,
  &.image-count-4,
  &.image-count-5,
  &.image-count-6 {
    grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
    .post-image-container {
      height: 150px;
    }
  }

  &.image-count-7,
  &.image-count-8,
  &.image-count-9,
  &.image-count-10 {
    grid-template-columns: repeat(auto-fill, minmax(120px, 1fr));
    .post-image-container {
      height: 120px;
    }
  }

  @media (max-width: 768px) {
    &.image-count-1 {
      .post-image-container {
        height: 300px;
      }
    }
    &.image-count-2 {
      .post-image-container {
        height: 200px;
      }
    }
    &.image-count-3,
    &.image-count-4,
    &.image-count-5,
    &.image-count-6 {
      .post-image-container {
        height: 120px;
      }
    }
    &.image-count-7,
    &.image-count-8,
    &.image-count-9,
    &.image-count-10 {
      .post-image-container {
        height: 100px;
      }
    }
  }
}

.no-image-placeholder {
  width: 100%;
  height: 200px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--va-background-secondary);
  color: var(--va-text-secondary);
  font-size: 1rem;
  border-radius: 12px;
  opacity: 0.7;
}

.post-header {
  display: flex;
  justify-content: flex-start;
  align-items: center;
  margin-bottom: 12px;
}

.user-avatar {
  width: 40px;
  height: 40px;
  border-radius: 50%;
  object-fit: cover;
}

.avatar-placeholder {
  width: 40px;
  height: 40px;
  border-radius: 100%;
  background-color: var(--primary-color);
  display: flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  font-weight: bold;
  font-size: 18px;
}

.post-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-top: 16px;
  padding: 12px;
  background: var(--va-background-secondary);
  border-radius: 8px;
  border: 1px solid var(--border-color);
}

.meta-item {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 0.85rem;
  color: var(--va-text-secondary);
  opacity: 0.9;

  .va-icon {
    color: var(--primary-color);
  }
}

.edited-mark {
  color: var(--va-warning);
}

.user-info {
  display: flex;
  align-items: center;
  gap: 8px;
  text-decoration: none;
  color: inherit;

  &:hover {
    .username {
      color: var(--primary-color);
    }
  }
}

.username {
  font-weight: 600;
  transition: color 0.2s;
}

.post-content {
  margin-top: 12px;

  h3 {
    font-size: 1.2rem;
    font-weight: 600;
    color: var(--primary-color);
    margin-bottom: 8px;
  }
}

.description {
  margin: 12px 0;
  line-height: 1.5;
  color: var(--primary-color);
}

.tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 12px 0;
}

.post-actions {
  display: flex;
  gap: 16px;
  margin: 12px 0;
  border-top: 1px solid var(--border-color);
  padding-top: 12px;
}

.action-button {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 12px;
  background: none;
  border: none;
  border-radius: 8px;
  color: var(--va-text-primary);
  cursor: pointer;
  transition: all 0.2s ease;

  &:hover {
    background: var(--va-background-secondary);
    transform: translateY(-2px);
  }

  .va-icon {
    font-size: 20px;
  }
}

.like-button {
  position: relative;
  transition: all 0.3s cubic-bezier(0.175, 0.885, 0.32, 1.275);

  &.liked {
    transform: scale(1.1);
  }

  .like-icon {
    transition: transform 0.3s cubic-bezier(0.175, 0.885, 0.32, 1.275);
  }

  &:hover .like-icon {
    transform: scale(1.2);
  }

  &.liked .like-icon {
    animation: likeAnimation 0.3s cubic-bezier(0.175, 0.885, 0.32, 1.275);
  }
}

@keyframes likeAnimation {
  0%,
  100% {
    transform: scale(1);
  }
  50% {
    transform: scale(1.3);
  }
}

.like-count {
  min-width: 20px;
  text-align: center;
}

.comments-section {
  margin-top: 16px;
  padding-top: 16px;
  border-top: 1px solid var(--border-color);
}

.comment {
  margin-bottom: 12px;
  padding: 8px;
  background: var(--va-background-secondary);
  border-radius: 8px;
}

.comment-header {
  display: flex;
  justify-content: space-between;
  margin-bottom: 4px;
}

.comment-user {
  font-weight: 600;
  color: var(--primary-color);
}

.comment-date {
  font-size: 0.8rem;
  opacity: 0.7;
}

.comment-text {
  line-height: 1.4;
  color: var(--va-text-primary);
}
</style>
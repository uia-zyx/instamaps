<template>
  <div class="post-view">
    <!-- Loading State -->
    <div v-if="isLoading" class="loading-state">
      <VaSkeleton height="400px" class="post-skeleton" />
      <VaSkeleton height="20px" width="60%" class="mt-4" />
      <VaSkeleton height="20px" width="40%" class="mt-2" />
    </div>

    <!-- Error State -->
    <div v-else-if="error" class="error-state">
      <p class="error-text">{{ t(error) }}</p>
      <VaButton @click="fetchPost" color="primary" class="retry-button">
        {{ t("app.tryAgain") }}
      </VaButton>
    </div>

    <!-- Post Content -->
    <div v-else-if="currentPost" class="post-content">
      <!-- Header -->
      <header class="post-header">
        <h1 class="post-title" :aria-label="currentPost.title">
          {{ currentPost.title }}
        </h1>
        <div class="post-meta-header">
          <div class="author-info">
            <img
              v-if="currentPost.author.avatar_url"
              :src="currentPost.author.avatar_url"
              alt="Author avatar"
              class="author-avatar"
              loading="lazy"
            />
            <span class="author-username">{{ currentPost.author.username }}</span>
          </div>
          <div class="post-date-info">
            <span class="post-date">
              {{ new Date(currentPost.created_at).toLocaleDateString("ru-RU") }}
            </span>
            <span v-if="currentPost.is_edited" class="edited-label"> ({{ t("app.edited") }}) </span>
          </div>
        </div>
      </header>

      <!-- Images -->
      <section v-if="currentPost.images.length" class="post-images" aria-label="Post images">
        <div :class="['image-gallery', `image-count-${currentPost.images.length}`]">
          <img
            v-for="(image, index) in currentPost.images"
            :key="image.id"
            :src="API_URL + image.preview_url"
            :alt="`${currentPost.title} image ${index + 1}`"
            class="post-image"
            loading="lazy"
            @click="openFullImage(image.full_url)"
          />
        </div>
      </section>

      <!-- Metadata -->
      <section class="post-metadata" aria-label="Post metadata">
        <VaChip color="info" class="meta-chip" outline>
          {{ t("app.views") }} {{ currentPost.views }}
        </VaChip>
        <VaChip v-if="currentPost.category" color="warning" class="meta-chip" outline>
          {{ currentPost.category }}
        </VaChip>
        <div v-if="currentPost.tags?.length" class="tags">
          <VaChip
            v-for="tag in currentPost.tags"
            :key="tag"
            size="small"
            color="secondary"
            class="tag-chip"
            outline
          >
            #{{ tag }}
          </VaChip>
        </div>
      </section>

      <!-- Description -->
      <section
        v-if="currentPost.description"
        class="post-description"
        aria-label="Post description"
      >
        <p>{{ currentPost.description }}</p>
      </section>

      <!-- Location and Map -->
      <section class="post-location" aria-label="Post location">
        <h2 class="location-title">{{ t("app.location") }}: {{ currentPost.place_name }}</h2>
        <div class="map-wrapper" :class="{ 'map-fullscreen': isMapFullscreen }">
          <MapContainer
            :coordinates="currentPost.location.coordinates"
            :place-name="currentPost.place_name"
            :fullscreen="isMapFullscreen"
            @toggle-fullscreen="isMapFullscreen = !isMapFullscreen"
          />
        </div>
      </section>

      <!-- Actions -->
      <section class="post-actions" aria-label="Post actions">
        <VaButton
          :class="{ 'like-button': true, liked: isLiked, animating: isLikeAnimating }"
          :disabled="isLikeAnimating"
          @click="handleLike"
          @keydown.enter="handleLike"
          aria-label="Like post"
        >
          <VaIcon :name="isLiked ? 'heart' : 'heart_outline'" />
          <span class="likes-count">{{ currentPost.likes_count }}</span>
        </VaButton>
        <VaButton @click="handleShare" @keydown.enter="handleShare" aria-label="Share post">
          <VaIcon name="share" />
          {{ t("app.share") }}
        </VaButton>
      </section>

      <!-- Comments -->
      <section class="post-comments" aria-label="Post comments">
        <h2 class="comments-title">
          {{ t("app.comments", { count: currentPost.comments.length }) }}
        </h2>
        <div v-if="currentPost.comments.length" class="comments-list">
          <div v-for="(comment, index) in displayedComments" :key="comment.id" class="comment">
            <div class="comment-header">
              <span class="comment-user">{{ comment.user }}</span>
              <span class="comment-date">
                {{ new Date(comment.createdAt).toLocaleDateString("ru-RU") }}
              </span>
            </div>
            <p class="comment-text">{{ comment.text }}</p>
          </div>
          <VaButton
            v-if="currentPost.comments.length > displayedComments.length"
            @click="loadMoreComments"
            class="load-more-button"
          >
            {{ t("app.loadMore") }}
          </VaButton>
        </div>
        <p v-else class="no-comments">{{ t("app.noComments") }}</p>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { useI18n } from "vue-i18n";
import { usePostStore, type Post } from "../stores/post";
import { useAuthStore } from "../stores/auth";
import { showToast } from "../utils/toast";
import MapContainer from "../components/post/MapContainer.vue";
import { VaIcon, VaChip, VaButton, VaSkeleton } from "vuestic-ui";
import { API_URL } from "@/config";

// i18n, routing, and store setup
const { t } = useI18n();
const route = useRoute();
const router = useRouter();
const postStore = usePostStore();
const authStore = useAuthStore();

// Reactive state
const isLoading = ref(true);
const error = ref<string | null>(null);
const isMapFullscreen = ref(false);
const isLikeAnimating = ref(false);
const currentPost = ref<Post | null>(null);
const postId = computed(() => route.params.id?.toString());

// Comments pagination
const commentsPerPage = 5;
const displayedCommentsCount = ref(commentsPerPage);
const displayedComments = computed(() => {
  return currentPost.value?.comments.slice(0, displayedCommentsCount.value) || [];
});

// Like status
const isLiked = computed(() => {
  if (!authStore.user || !currentPost.value) return false;
  return postStore.isLiked(currentPost.value.id, authStore.user.id);
});

// Fetch post data
async function fetchPost() {
  if (!postId.value) {
    router.push("/search");
    return;
  }

  isLoading.value = true;
  error.value = null;

  try {
    const fetchedPost = await postStore.fetchPostById(postId.value);
    if (!fetchedPost) {
      error.value = "app.postNotFound";
      return;
    }
    currentPost.value = fetchedPost;
    displayedCommentsCount.value = commentsPerPage; // Reset comments pagination
  } catch (err) {
    error.value = "app.errorLoadingPost";
    console.error("Error fetching post:", err);
  } finally {
    isLoading.value = false;
  }
}

// Like/unlike post
async function handleLike() {
  if (!authStore.isAuthenticated) {
    showToast(t("app.loginRequired"), "info");
    return;
  }

  if (!currentPost.value || !authStore.user || isLikeAnimating.value) return;

  isLikeAnimating.value = true;
  try {
    await postStore.toggleLike(currentPost.value.id, authStore.user.id);
    showToast(isLiked.value ? t("app.postLiked") : t("app.postUnliked"), "success");
  } catch (err) {
    showToast(t("app.errorOccurred"), "error");
  } finally {
    setTimeout(() => {
      isLikeAnimating.value = false;
    }, 500);
  }
}

// Share post
async function handleShare() {
  try {
    await navigator.share({
      title: currentPost.value?.title,
      text: currentPost.value?.description,
      url: window.location.href,
    });
    showToast(t("app.sharedSuccessfully"), "success");
  } catch (err) {
    await navigator.clipboard.writeText(window.location.href);
    showToast(t("app.linkCopied"), "success");
  }
}

// Open full image in new tab
function openFullImage(url: string) {
  window.open(url, "_blank");
}

// Load more comments
function loadMoreComments() {
  displayedCommentsCount.value += commentsPerPage;
}

// Watch for route changes
watch(() => route.params.id, fetchPost, { immediate: true });
</script>

<style scoped lang="scss">
.post-view {
  max-width: 900px;
  margin: 2rem auto;
  padding: 2rem;
  background: #f8faff;
  border-radius: 16px;
  box-shadow: 0 6px 20px rgba(0, 0, 0, 0.1);
  transition: all 0.3s ease;
}

/* Loading and Error States */
.loading-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 1rem;
}

.post-skeleton {
  width: 100%;
  border-radius: 12px;
}

.error-state {
  text-align: center;
  padding: 2rem;
}

.error-text {
  color: var(--va-danger);
  font-size: 1.2rem;
  margin-bottom: 1rem;
}

.retry-button {
  font-size: 1rem;
}

/* Post Content */
.post-content {
  display: flex;
  flex-direction: column;
  gap: 2rem;
}

/* Header */
.post-header {
  text-align: center;
}

.post-title {
  font-size: 2.5rem;
  font-weight: 700;
  color: #2c3e50;
  margin-bottom: 1rem;
  line-height: 1.2;
  transition: color 0.3s ease;

  &:hover {
    color: var(--va-primary);
  }
}

.post-meta-header {
  display: flex;
  justify-content: center;
  align-items: center;
  gap: 1rem;
  font-size: 0.95rem;
  color: #7f8c8d;
}

.author-info {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}

.author-avatar {
  width: 36px;
  height: 36px;
  border-radius: 50%;
  object-fit: cover;
  border: 2px solid var(--va-primary);
}

.author-username {
  font-weight: 600;
  color: #34495e;
}

.post-date-info {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}

.post-date {
  font-style: italic;
}

.edited-label {
  color: #e67e22;
  font-size: 0.85rem;
}

/* Images */
.post-images {
  margin: 1.5rem 0;
}

.image-gallery {
  display: grid;
  gap: 8px;
  width: 100%;
  padding: 8px;
  background-color: #ffffff; /* Adjust to match your --background-color */
  border-radius: 12px 12px 0 0;

  &.image-count-1 {
    grid-template-columns: 1fr;
    .post-image {
      aspect-ratio: 4 / 3;
    }
  }

  &.image-count-2 {
    grid-template-columns: repeat(2, 1fr);
    .post-image {
      aspect-ratio: 1 / 1;
      max-height: 200px;
    }
  }

  &.image-count-3,
  &.image-count-4,
  &.image-count-5,
  &.image-count-6 {
    grid-template-columns: repeat(auto-fill, minmax(120px, 1fr));
    .post-image {
      aspect-ratio: 1 / 1;
      max-height: 150px;
    }
  }

  &.image-count-7,
  &.image-count-8,
  &.image-count-9,
  &.image-count-10 {
    grid-template-columns: repeat(auto-fill, minmax(100px, 1fr));
    .post-image {
      aspect-ratio: 1 / 1;
      max-height: 120px;
    }
  }

  @media (max-width: 768px) {
    padding: 6px;
    &.image-count-1 {
      .post-image {
        max-height: 250px;
      }
    }
    &.image-count-2 {
      .post-image {
        max-height: 150px;
      }
    }
    &.image-count-3,
    &.image-count-4,
    &.image-count-5,
    &.image-count-6 {
      .post-image {
        max-height: 120px;
      }
    }
    &.image-count-7,
    &.image-count-8,
    &.image-count-9,
    &.image-count-10 {
      .post-image {
        max-height: 100px;
      }
    }
  }
}

.post-image {
  width: 100%;
  height: 100%;
  object-fit: cover;
  border-radius: 8px;
  cursor: pointer;
  transition: transform 0.3s ease, box-shadow 0.3s ease;

  &:hover {
    transform: scale(1.03);
    box-shadow: 0 4px 15px rgba(0, 0, 0, 0.15);
  }
}

/* Metadata */
.post-metadata {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
  justify-content: center;
}

.meta-chip {
  font-size: 0.9rem;
  transition: transform 0.2s ease;

  &:hover {
    transform: scale(1.05);
  }
}

.tags {
  display: flex;
  gap: 0.5rem;
  margin-top: 0.5rem;
}

.tag-chip {
  font-size: 0.8rem;
}

/* Description */
.post-description {
  font-size: 1.1rem;
  line-height: 1.7;
  color: #34495e;
  background: #ffffff;
  padding: 1.5rem;
  border-radius: 12px;
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.05);
}

/* Location and Map */
.post-location {
  margin-top: 2rem;
}

.location-title {
  font-size: 1.4rem;
  font-weight: 600;
  color: #2c3e50;
  margin-bottom: 1rem;
}

.map-wrapper {
  height: 350px;
  border-radius: 12px;
  overflow: hidden;
  transition: all 0.3s ease;

  &.map-fullscreen {
    position: fixed;
    top: 0;
    left: 0;
    right: 0;
    bottom: 0;
    z-index: 1000;
    height: 100vh;
  }
}

/* Actions */
.post-actions {
  display: flex;
  justify-content: center;
  gap: 1rem;
  margin: 2rem 0;
}

.like-button {
  position: relative;
  transition: all 0.3s ease;

  &.liked {
    background: var(--va-danger);
    color: white;
  }

  &.animating {
    animation: pulse 0.5s ease;
  }
}

.likes-count {
  margin-left: 0.5rem;
  font-weight: 600;
}

@keyframes pulse {
  0% {
    transform: scale(1);
  }
  50% {
    transform: scale(1.1);
  }
  100% {
    transform: scale(1);
  }
}

/* Comments */
.post-comments {
  margin-top: 2rem;
}

.comments-title {
  font-size: 1.4rem;
  font-weight: 600;
  color: #2c3e50;
  margin-bottom: 1.5rem;
}

.comments-list {
  display: flex;
  flex-direction: column;
  gap: 1rem;
}

.comment {
  background: #ffffff;
  padding: 1.2rem;
  border-radius: 12px;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.05);
  transition: transform 0.2s ease;

  &:hover {
    transform: translateY(-2px);
  }
}

.comment-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 0.9rem;
  color: #7f8c8d;
  margin-bottom: 0.5rem;
}

.comment-user {
  font-weight: 600;
  color: #34495e;
}

.comment-date {
  font-style: italic;
}

.comment-text {
  font-size: 1rem;
  color: #34495e;
  line-height: 1.5;
}

.no-comments {
  text-align: center;
  font-style: italic;
  color: #7f8c8d;
  padding: 1rem;
}

.load-more-button {
  display: block;
  margin: 1.5rem auto;
  font-size: 0.95rem;
}

/* Responsive Design */
@media (max-width: 768px) {
  .post-view {
    padding: 1.5rem;
    margin: 1rem;
  }

  .post-title {
    font-size: 2rem;
  }

  .post-image {
    height: 180px;
  }

  .map-wrapper {
    height: 300px;
  }

  .post-meta-header {
    flex-direction: column;
    gap: 0.5rem;
  }
}

@media (max-width: 480px) {
  .post-title {
    font-size: 1.8rem;
  }

  .post-image {
    height: 150px;
  }

  .map-wrapper {
    height: 250px;
  }

  .post-actions {
    flex-direction: column;
    gap: 0.75rem;
  }
}
</style>

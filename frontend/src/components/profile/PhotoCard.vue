<template>
  <div class="PhotoCard">
    <div class="images-container" :class="`image-count-${post.images?.length || 0}`">
      <img
        v-for="(image, index) in post.images"
        :key="index"
        :src="API_URL + image.preview_url"
        :alt="`Post image ${index + 1}`"
        loading="lazy"
        decoding="async"
        class="post-image"
        @click="openImage(image)"
      />
    </div>
    <div class="info-bar">
      <div class="stats">
        <span class="stat">
          <h4 class="stat-text">{{ post.title }}</h4>
        </span>
      </div>

      <div class="stats">
        <span class="stat">
          <VaIcon name="favorite" color="var(--accent-color)" size="16px" />
          <span class="stat-text">{{ post.likes_count }}</span>
        </span>
        <span class="stat">
          <VaIcon name="comment" color="var(--accent-color)" size="16px" />
          <span class="stat-text">{{ post.comments?.length || 0 }}</span>
        </span>
      </div>
      <div class="status">
        <span :class="statusClasses">{{ is_public ? "Опубликовано" : "Не опубликовано" }}</span>
        <VaButton
          v-if="!is_public"
          preset="primary"
          size="small"
          class="location-button"
          @click.stop="addLocation"
        >
          Добавить локацию
        </VaButton>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { API_URL } from "@/config";
import type { ImagePost, Post } from "@/stores/post";
import { computed } from "vue";

const { post } = defineProps<{
  post: Post;
}>();

const emit = defineEmits<{
  (e: "open-image", post: ImagePost): void;
  (e: "add-location", post: Post): void;
}>();

const openImage = (post: ImagePost) => {
  emit("open-image", post);
};

const addLocation = () => {
  emit("add-location", post);
};

const is_public = computed(() => {
  return post.status === "published" || post.status === "archived";
});

const statusClasses = computed(() => ({
  "status-text": true,
  "status-published": is_public.value,
  "status-unpublished": !is_public.value,
}));
</script>

<style lang="scss" scoped>
.PhotoCard {
  display: flex;
  flex-direction: column;
  background-color: var(--surface-color);
  border: 1px solid var(--border-color);
  border-radius: 16px;
  box-shadow: var(--shadow);
  overflow: hidden;
  transition: transform 0.3s ease, box-shadow 0.3s ease;
  max-width: 400px;
  margin: 0 auto;

 
}

.images-container {
  display: grid;
  gap: 8px;
  width: 100%;
  padding: 8px;
  background-color: var(--background-color);
  border-radius: 12px 12px 0 0;

  &.image-count-1 {
    grid-template-columns: 1fr;
    .post-image {
      aspect-ratio: 4 / 3;
      max-height: 350px;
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
  }
}

.info-bar {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 12px;
  background: var(--white-transparent);
  border-top: 1px solid var(--border-color);
  opacity: 0.9;
  transition: opacity 0.3s ease;

  .PhotoCard:hover & {
    opacity: 1;
  }
}

.stats {
  display: flex;
  gap: 16px;
  align-items: center;
}

.stat {
  display: flex;
  align-items: center;
  gap: 6px;
}

.stat-text {
  color: var(--primary-color);
  font-size: 15px;
  font-weight: 600;
  text-shadow: 0 1px 2px rgba(0, 0, 0, 0.1);
}

.status {
  display: flex;
  align-items: center;
  gap: 12px;
}

.status-text {
  color: var(--primary-color);
  font-size: 15px;
  font-weight: 600;
  text-shadow: 0 1px 2px rgba(0, 0, 0, 0.1);

  &.status-published {
    color: var(--success-color);
  }

  &.status-unpublished {
    color: var(--error-color);
  }
}

.location-button {
  background-color: var(--accent-color);
  color: var(--surface-color);
  border-radius: 8px;
  padding: 6px 12px;
  font-size: 14px;
  font-weight: 500;
  transition: background-color 0.2s ease, transform 0.2s ease;

  &:hover {
    background-color: var(--accent-hover);
    transform: scale(1.05);
  }

  &:disabled {
    background-color: var(--disabled-color);
    color: var(--disabled-text);
    cursor: not-allowed;
  }
}
</style>
<template>
  <div class="photo-grid">
    <div v-if="posts.length === 0" class="no-photos">
      <VaIcon name="image_not_supported" size="large" />
      <p>{{ $t("app.noPhotosYet") }}</p>
    </div>
    <div v-else class="grid">
      <div v-for="post in posts" :key="post.id" class="grid-item">
        <PhotoCart
          :post="post"
          @open-image="openImage"
          @add-location="$emit('add-location', $event)"
        />
      </div>
    </div>

    <FullscreenImage
      v-model="isFullscreen"
      :src="API_URL + selectedImage?.thumb_url || ''"
      :alt="''"
    />
  </div>
</template>

<script setup lang="ts">
import { VaIcon } from "vuestic-ui";
import { ref } from "vue";
import type { ImagePost, Post } from "../../stores/post";
import { useRouter } from "vue-router";
import FullscreenImage from "../common/FullscreenImage.vue";
import { API_URL } from "@/config";
import PhotoCart from "./PhotoCard.vue";

const props = defineProps<{
  posts: Post[];
}>();

const router = useRouter();
const isFullscreen = ref(false);
const selectedImage = ref<ImagePost | null>(null);

defineEmits<{
  (e: "add-location", post: Post): void;
}>();

function openImage(post: ImagePost) {
  // При клике сначала показываем во весь экран
  selectedImage.value = post;
  isFullscreen.value = true;

  // Если пользователь закрыл просмотр, переходим на страницу поста
  setTimeout(() => {
    if (!isFullscreen.value) {
      router.push(`/post/${post.id}`);
    }
  }, 300);
}
</script>

<style scoped lang="scss">
.photo-grid {
  width: 100%;
}

.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 16px;
}

.grid-item {
  position: relative;

  overflow: hidden;
  border-radius: 8px;
  transition: transform 0.2s;
 
}

.no-photos {
  text-align: center;
  padding: 48px;
  color: var(--primary-color);
  background: var(--white-transparent);
  border-radius: 12px;
  box-shadow: var(--shadow);

  .va-icon {
    font-size: 48px;
    margin-bottom: 16px;
    opacity: 0.5;
  }

  p {
    font-size: 1.1rem;
    opacity: 0.8;
  }
}
</style>

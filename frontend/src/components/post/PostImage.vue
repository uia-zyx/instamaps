<template>
  <div class="post-image-container">
    <ImageSkeleton v-if="!imageSrcPreview" />
    <img
      v-else="imageSrc"
      :src="imageSrcPreview"
      :alt="props.alt"
      class="post-image"
      loading="lazy"
      @click="isFullscreen = true;fetchImage(props.full_url, false)" 
    />
    <div v-if="error" class="error-overlay">
      <VaIcon name="broken_image" />
      <p>{{ $t("app.imageLoadError") }}: {{ props.preview_url }}</p>
    </div>
    <FullscreenImage
     
      v-model="isFullscreen"
      v-if="imageSrcFull"
      :src="imageSrcFull"
      :alt="props.alt"
    />
  </div>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { VaIcon } from "vuestic-ui";
import ImageSkeleton from "../common/ImageSkeleton.vue";
import FullscreenImage from "../common/FullscreenImage.vue";
import { API_URL } from "@/config";

const props = defineProps<{
  thumb_url?: string;
  preview_url: string;
  full_url: string;
  alt: string;
}>();

const imageSrcPreview = ref<string | null>(null);
const imageSrcFull = ref<string | null>(null);
const error = ref(false);

const fetchImage = async (url: string, isPreview: boolean = true) => {
  try {
    if (imageSrcPreview.value && (isPreview)) {
      return;
    }
    if (imageSrcFull.value && (!isPreview)) {
      return;
    }

    const response = await fetch(`${API_URL}${url}`);
    if (!response.ok) {
      throw new Error("Ошибка при загрузке изображения");
    }
    const imageUrl = response.url;
    if (isPreview) {
      imageSrcPreview.value = imageUrl;
    } else {
      imageSrcFull.value = imageUrl;
    }
  } catch (err) {
    console.error("Ошибка:", err);
    error.value = true;
    if (isPreview) {
      imageSrcPreview.value = null;
    } else {
      imageSrcFull.value = null;
    }
  }
};

fetchImage(props.preview_url, true);

const isFullscreen = ref(false);
</script>

<style scoped lang="scss">
.post-image-container {
  position: relative;
  width: 100%;
  border-radius: 8px;
  overflow: hidden;
  background: var(--va-background-secondary);

  &.loading {
    animation: pulse 1.5s ease-in-out infinite;
  }
}

.post-image {
  width: 100%;
  height: 100%;
  object-fit: cover;
  transition: transform 0.3s ease;
  cursor: zoom-in;

  &:hover {
    transform: scale(1.02);
  }

  &.low-res {
    filter: blur(3px);
    opacity: 0.7;
  }
}

.error-overlay {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  background: var(--va-background-primary);
  color: var(--va-text-secondary);

  .va-icon {
    font-size: 32px;
    opacity: 0.5;
  }

  p {
    font-size: 0.8rem;
    opacity: 0.7;
  }
}

@keyframes pulse {
  0% {
    opacity: 1;
  }
  50% {
    opacity: 0.5;
  }
  100% {
    opacity: 1;
  }
}
</style>

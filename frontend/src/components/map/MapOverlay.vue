<template>
  <VaCard class="map-overlay" v-if="post" @click="goToPost" :class="{ clickable: !staticMode }">
    <VaCardTitle>{{ post.title }}</VaCardTitle>


    <VaCardContent v-if="post.place_name">
   
    <div class="images-container">
      <img
        v-for="(image, index) in post.images.slice(0, 12)"
        :key="image.id"
        :src="API_URL + image.thumb_url"
        alt="Post image"
        class="post-image"
      />
    </div>
      <p class="location-text">   {{ post.place_name }}</p>
    </VaCardContent>
  </VaCard>
</template>

<script setup lang="ts">
import { VaCard, VaCardTitle, VaCardContent, VaIcon } from "vuestic-ui";
import { type Post } from "../../stores/post";
import { useRouter } from "vue-router";
import { API_URL } from "@/config";

const router = useRouter();
const props = defineProps<{
  post: Post | null;
  staticMode?: boolean;
}>();

const goToPost = () => {
  if (props.post && !props.staticMode) {
    router.push(`/post/${props.post.id}`);
  }
};
</script>

<style scoped lang="scss">
.images-container {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 8px 0;
}

.post-image {
  width: 60px;
  height: 60px;
  object-fit: cover;
  border-radius: 4px;
}
.map-overlay {
  background: rgba(var(--va-background-primary-rgb), 0.9);
  backdrop-filter: blur(8px);
  box-shadow: var(--shadow);
  padding: 10px;
}

.clickable {
  cursor: pointer;
  transition: all 0.3s ease;

  &:hover {
    transform: translateY(-4px);
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.15);
  }
}

.location-text {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--va-text-secondary);

  .va-icon {
    font-size: 16px;
  }
}
</style>

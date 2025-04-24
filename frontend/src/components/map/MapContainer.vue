<template>
  <section class="map-container">
    <div id="map" ref="mapContainer"></div>
    <MapOverlay v-if="selectedPost" :post="selectedPost" />
    <div v-if="isLoading" class="loading">Загрузка...</div>
  </section>
</template>

<script setup lang="ts">
import { ref, onMounted, onUnmounted, watch, computed } from "vue";
import MapOverlay from "./MapOverlay.vue";
import type { Map, Marker } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";

import { showToast } from "../../utils/toast";
import { useRouter } from "vue-router";
import { usePostStore, type Post, type PostFilters } from "@/stores/post";
import { storeToRefs } from "pinia";

const mapContainer = ref<HTMLElement | null>(null);
let map: Map | null = null;
const markers = ref<Marker[]>([]); // Храним маркеры для очистки
const router = useRouter();
const currentPage = ref(1);
const limit = ref(20);

// Реактивные переменные для фильтров
const searchTitle = ref<string>("");
const bboxFilter = ref<string | null>(null);
const postStore = usePostStore();
const { posts, totalCount, isLoading,   totalPages } =  storeToRefs(postStore);
// Вычисляемый offset
const offset = computed(() => (currentPage.value - 1) * limit.value);

const props = defineProps<{
  selectedPost: Post | null;
  staticMode?: boolean;
}>();

const emit = defineEmits<{
  (e: "update-selected", post: Post): void;
}>();

// Типизация Post (должна соответствовать API)

// Очистка маркеров
function clearMarkers() {
  markers.value.forEach((marker) => marker.remove());
  markers.value = [];
}

// Создание маркера
function createMarker(post: Post) {
  if (!post.location || !map) return;

  const el = document.createElement("div");
  el.className = "custom-marker";
  el.style.width = "35px";
  el.style.height = "35px";
  el.style.borderRadius = "50%";
  el.style.overflow = "hidden";
  el.style.boxShadow = "0 2px 8px rgba(0,0,0,0.15)";
  el.style.border = "2px solid #fff";
  el.style.background = "#fff";
  el.style.cursor = "pointer";
  el.style.display = "flex";
  el.style.alignItems = "center";
  el.style.justifyContent = "center";

  // Векторная иконка (например, marker-pin)
  const svg = `
    <svg width="24" height="24" viewBox="0 0 24 24" fill="#007aff" xmlns="http://www.w3.org/2000/svg">
      <path d="M12 2C8.13 2 5 5.13 5 9C5 13.25 12 22 12 22C12 22 19 13.25 19 9C19 5.13 15.87 2 12 2ZM12 11.5C10.62 11.5 9.5 10.38 9.5 9C9.5 7.62 10.62 6.5 12 6.5C13.38 6.5 14.5 7.62 14.5 9C14.5 10.38 13.38 11.5 12 11.5Z"/>
    </svg>
  `;

  el.innerHTML = svg;

  el.addEventListener("click", () => {
    if (!props.staticMode) {
      emit("update-selected", post);
      const currentMarker = document.querySelector(".custom-marker.selected");
      if (currentMarker) currentMarker.classList.remove("selected");
      el.classList.add("selected");
    }
  });

  const marker = new (window as any).maplibregl.Marker({ element: el })
    .setLngLat([post.location.coordinates[0], post.location.coordinates[1]])
    .addTo(map);

  markers.value.push(marker);
}

// Получение постов с фильтрами
async function fetchPostsWithFilters() {
  try {
    const filters: PostFilters = {
      title: searchTitle.value || undefined,
      bbox: bboxFilter.value
        ? (bboxFilter.value.split(",").map(Number) as [number, number, number, number])
        : undefined,
      offset: offset.value,
      limit: limit.value,
    };

    await postStore.fetchPosts(filters);
    // Обновляем маркеры
    clearMarkers();
    posts.value.forEach((post) => {
      if (post.location) {
        createMarker(post);
      }
    });
  } catch (err) {
    showToast("Ошибка при загрузке постов", "error");
  }
}

 
// Настройка карты
function setupMap() {
  if (!mapContainer.value) return;
  import("maplibre-gl").then((maplibregl) => {
    (window as any).maplibregl = maplibregl;
    try {
      map = new maplibregl.Map({
        container: mapContainer.value!,
        style: "https://demotiles.maplibre.org/style.json",
        center:
          props.staticMode && props.selectedPost?.location
            ? [
                props.selectedPost.location!.coordinates[0],
                props.selectedPost.location!.coordinates[1],
              ]
            : [0, 0],
        zoom: props.staticMode ? 10 : 2,
        interactive: !props.staticMode,
      });

      if (!props.staticMode) {
        map.addControl(new maplibregl.NavigationControl());
      }

      map.on("load", () => {
        if (props.staticMode && props.selectedPost) {
          createMarker(props.selectedPost);
          map?.setCenter([
            props.selectedPost.location!.coordinates[0],
            props.selectedPost.location!.coordinates[1],
          ]);
          map?.setZoom(10);
        } else {
          // Начальная загрузка постов
          fetchPostsWithFilters();
        }
      });

      // Обновление постов при перемещении карты
      if (!props.staticMode) {
        map.on("moveend", () => {
          const bounds = map?.getBounds();
          if (bounds) {
            const min_lon = bounds.getWest();
            const min_lat = bounds.getSouth();
            const max_lon = bounds.getEast();
            const max_lat = bounds.getNorth();
            bboxFilter.value = `${min_lon},${min_lat},${max_lon},${max_lat}`;
            currentPage.value = 1; // Сбрасываем на первую страницу
            fetchPostsWithFilters();
          }
        });
      }

      window.addEventListener("resize", () => map?.resize());
    } catch (error) {
      showToast("Failed to load map", "error");
    }
  });
}

onMounted(setupMap);

watch(
  () => props.selectedPost,
  (newVal) => {
    if (props.staticMode && map && newVal && newVal.location) {
      map.setCenter([newVal.location!.coordinates[0], newVal.location!.coordinates[1]]);
      map.setZoom(10);
      clearMarkers();
      createMarker(newVal);
    }
  }
);

onUnmounted(() => {
  if (map) {
    map.remove();
    map = null;
  }
  window.removeEventListener("resize", () => map?.resize());
});
</script>

<style scoped>
.map-container {
  position: relative;
  flex: 1;
  display: flex;
  border-radius: 12px;
  overflow: hidden;
  background: var(--va-background-primary);
  box-shadow: var(--shadow);
}

#map {
  width: 100%;
  height: 100%;
  min-height: 300px;
  border-radius: 12px;
}

.map-overlay {
  position: absolute;
  top: 16px;
  left: 16px;
  max-width: 280px;
  z-index: 2;
  backdrop-filter: blur(8px);
  transition: transform 0.3s ease, opacity 0.3s ease;
}

.custom-marker {
  transition: transform 0.2s ease;
}

.custom-marker:hover {
  transform: scale(1.15);
  z-index: 10;
}

.custom-marker.selected {
  transform: scale(1.15);
  z-index: 11;
  box-shadow: 0 0 0 4px var(--va-primary), 0 4px 16px rgba(0, 0, 0, 0.2);
}

.loading,
.error {
  position: absolute;
  top: 10px;
  right: 10px;
  padding: 8px 16px;
  border-radius: 4px;
  background: rgba(0, 0, 0, 0.7);
  color: white;
  z-index: 3;
}

.pagination {
  position: absolute;
  bottom: 10px;
  right: 10px;
  padding: 8px 16px;
  background: rgba(255, 255, 255, 0.9);
  border-radius: 4px;
  z-index: 3;
}

@media (max-width: 768px) {
  .map-container {
    padding: 0;
    border-radius: 8px;
  }

  #map {
    min-height: 200px;
    border-radius: 8px;
  }

  .map-overlay {
    width: calc(100% - 32px);
    max-width: none;
    left: 16px;
  }

  .custom-marker {
    width: 40px !important;
    height: 40px !important;
  }
}
</style>

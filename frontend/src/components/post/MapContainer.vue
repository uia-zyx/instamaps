```vue
<template>
  <div class="map-container" :class="{ 'fullscreen': fullscreen }" ref="mapContainer">
    <VaButton
      class="fullscreen-toggle"
      :icon="fullscreen ? 'fullscreen_exit' : 'fullscreen'"
      @click="toggleFullscreen"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, onUnmounted, watch } from 'vue';
import maplibregl from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import { VaButton } from 'vuestic-ui';

 
const props = defineProps<{
  coordinates: [number, number];
  placeName?: string;
  fullscreen?: boolean;
}>();

const emit = defineEmits(['toggle-fullscreen']);

const mapContainer = ref<HTMLElement | null>(null);
let map: maplibregl.Map | null = null;

function initializeMap() {
  if (!mapContainer.value) return;

  map = new maplibregl.Map({
    container: mapContainer.value,
       style: "https://demotiles.maplibre.org/style.json",
    center: [0, 0], // Initial center, updated later
    zoom: 12,
  });

  // Add navigation controls
  map.addControl(new maplibregl.NavigationControl(), 'top-right');

  // Wait for the map to load before adding the marker
  map.on('load', () => {
    updateMarker();
  });
}

function updateMarker() {
  if (!map || !props.coordinates) return;

  // Update map center
  map.setCenter(props.coordinates);

  // Remove existing markers
  const existingMarkers = document.getElementsByClassName('maplibre-gl-marker');
  Array.from(existingMarkers).forEach(marker => marker.remove());

  // Add new marker with popup
  new maplibregl.Marker()
    .setLngLat(props.coordinates)
    .setPopup(
      new maplibregl.Popup({ offset: 25 }).setHTML(
        `<h3>${props.placeName}</h3>`
      )
    )
    .addTo(map);
}

function toggleFullscreen() {
  emit('toggle-fullscreen');
}

watch(() => props.coordinates, updateMarker, { deep: true });
watch(() => props.fullscreen, (isFullscreen) => {
  if (map) {
    map.resize();
  }
});

onMounted(() => {
  initializeMap();
});

onUnmounted(() => {
  if (map) {
    map.remove();
    map = null;
  }
});
</script>

<style scoped lang="scss">
.map-container {
  position: relative;
  width: 100%;
  height: 300px;
  border-radius: 8px;
  overflow: hidden;
  transition: all 0.3s ease;

  &.fullscreen {
    position: fixed;
    top: 0;
    left: 0;
    right: 0;
    bottom: 0;
    z-index: 1000;
    height: 100vh;
  }
}

.fullscreen-toggle {
  position: absolute;
  top: 10px;
  right: 10px;
  z-index: 10;
  background: var(--va-background);
  color: var(--va-primary);
}
</style>
```
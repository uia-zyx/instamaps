<template>
  <div class="map-modal">
    <div class="map-container">
      <div ref="mapContainer" class="map"></div>
      <div class="controls">
        <VaButton preset="danger" @click="close">Отмена</VaButton>
        <VaButton
          v-if="selectedCoordinates"
          preset="primary"
          @click="confirmSelection"
        >
          Выбрать
        </VaButton>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, onUnmounted } from "vue";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";

export interface Coordinates {
  lng: number;
  lat: number;
}

const emit = defineEmits<{
  (e: "update:isOpen", value: boolean): void;
  (e: "select-location", coordinates: Coordinates): void;
}>();

const map = ref<maplibregl.Map | null>(null);
const mapContainer = ref<HTMLElement | null>(null);
const selectedCoordinates = ref<Coordinates | null>(null);
let marker: maplibregl.Marker | null = null;

onMounted(() => {
  if (mapContainer.value) {
    map.value = new maplibregl.Map({
      container: mapContainer.value,
      style: "https://demotiles.maplibre.org/style.json",
      center: [0, 0],
      zoom: 2,
    });

    map.value!.addControl(new maplibregl.NavigationControl(), "top-right");

    map.value.on("click", (e) => {
      const { lng, lat } = e.lngLat;
      selectedCoordinates.value = { lng, lat };

      // Remove existing marker if any
      if (marker) {
        marker.remove();
      }

      // Add new marker at clicked location
      marker = new maplibregl.Marker()
        .setLngLat([lng, lat])
        .addTo(map.value!);
    });
  }
});

onUnmounted(() => {
  if (map.value) {
    map.value.remove();
  }
  if (marker) {
    marker.remove();
  }
});

const confirmSelection = () => {
  if (selectedCoordinates.value) {
    emit("select-location", selectedCoordinates.value);
    close();
  }
};

const close = () => {
  selectedCoordinates.value = null;
  if (marker) {
    marker.remove();
    marker = null;
  }
  emit("update:isOpen", false);
};
</script>

<style lang="scss" scoped>
.map-modal {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  background: rgba(0, 0, 0, 0.8);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
}

.map-container {
  width: 80%;
  height: 80%;
  background: white;
  border-radius: 8px;
  overflow: hidden;
  position: relative;
}

.map {
  width: 100%;
  height: 100%;
}

.controls {
  position: absolute;
  top: 10px;
  left: 10px;
  display: flex;
  gap: 10px;
}
</style>
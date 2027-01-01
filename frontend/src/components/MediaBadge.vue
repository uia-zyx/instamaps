<script setup lang="ts">
import {computed} from 'vue'
import {type Media} from '../api'
import {isPanorama} from '../media-api'
const props=defineProps<{media?:Media;video?:boolean;panorama?:boolean}>()
const duration=computed(()=>{if(!props.media?.duration_ms)return '';const s=Math.round(props.media.duration_ms/1000);return Math.floor(s/60)+':'+String(s%60).padStart(2,'0')})
</script>
<template><span v-if="video||media?.kind==='video'" class="media-badge" aria-label="Видео"><svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true"><path fill="currentColor" d="M4 2l10 6-10 6z"/></svg>{{duration||'Видео'}}</span><span v-else-if="panorama||isPanorama(media)" class="media-badge" aria-label="Панорама 360°"><svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" aria-hidden="true"><circle cx="8" cy="8" r="6"/><ellipse cx="8" cy="8" rx="3" ry="6"/><path d="M2 8h12"/></svg>360°</span></template>
<style scoped>.media-badge{position:absolute;z-index:2;right:8px;top:8px;color:#fff;background:#141417da;border:1px solid #ffffff25;border-radius:8px;display:inline-flex;align-items:center;gap:4px;padding:4px 7px;font-size:12px;pointer-events:none;white-space:nowrap}</style>

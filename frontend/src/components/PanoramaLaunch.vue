<script setup lang="ts">
import {defineAsyncComponent,onBeforeUnmount,ref,watch} from 'vue'
import type {Media} from '../api'
import {isPanorama} from '../media-api'
const PhotoViewer=defineAsyncComponent(()=>import('./PhotoViewer.vue'))
const props=defineProps<{media?:Media;title:string;private?:boolean;compact?:boolean}>()
const open=ref(false)
watch(()=>props.media?.id,()=>{open.value=false})
onBeforeUnmount(()=>{open.value=false})
</script>
<template>
 <template v-if="isPanorama(media)&&media">
  <button class="panorama-launch text-btn" type="button" :class="{compact}" aria-label="Открыть панораму 360°" @click="open=true"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/></svg><span>360°</span></button>
  <Teleport to="body"><PhotoViewer v-if="open" :open="open" :images="[media]" :title="title" :index="0" :private="private" @close="open=false" @change="()=>{}"/></Teleport>
 </template>
</template>
<style scoped>
.panorama-launch{display:inline-flex!important;align-items:center;gap:4px;padding:4px 7px;border-radius:999px;border:1px solid var(--line);white-space:nowrap;min-height:36px;color:var(--ink);font-size:12px;background:var(--surface)}
.panorama-launch.compact{min-height:34px;padding:3px 6px}
@media(max-width:680px){.panorama-launch{min-height:40px}}
</style>

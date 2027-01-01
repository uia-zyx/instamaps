<script setup lang="ts">
import {computed,defineAsyncComponent,nextTick,onBeforeUnmount,ref,watch} from 'vue'
import type {Media} from '../api'
import Photo from './Photo.vue'
import MediaVideo from './MediaVideo.vue'
import {isVideo,isPanorama} from '../media-api'
import Icon from './Icon.vue'
const PanoramaViewer=defineAsyncComponent(()=>import('./PanoramaViewer.vue'))
const props=defineProps<{open:boolean;images:Media[];title:string;index:number;private?:boolean}>()
const emit=defineEmits<{close:[];change:[index:number]}>()
const dialog=ref<HTMLDialogElement>(),closeButton=ref<HTMLButtonElement>(),zoom=ref(false),panorama=ref(false)
const currentMedia=computed(()=>props.images[props.index])
const canPanorama=computed(()=>isPanorama(currentMedia.value))
let trigger:HTMLElement|null=null
function shift(delta:number){if(props.images.length<2)return;emit('change',(props.index+delta+props.images.length)%props.images.length)}
function dismiss(){emit('close')}
function keydown(event:KeyboardEvent){if(!(event.target instanceof HTMLVideoElement)&&(event.key==='ArrowLeft'||event.key==='ArrowRight')){event.preventDefault();shift(event.key==='ArrowLeft'?-1:1)}}
watch(()=>props.index,()=>{zoom.value=false;panorama.value=canPanorama.value})
watch(()=>props.open,async open=>{
 await nextTick();if(!dialog.value)return
 if(open){panorama.value=canPanorama.value;trigger=document.activeElement instanceof HTMLElement?document.activeElement:null;if(!dialog.value.open)dialog.value.showModal();closeButton.value?.focus()}
 else{if(dialog.value.open)dialog.value.close();zoom.value=false;panorama.value=false;trigger?.focus({preventScroll:true});trigger=null}
},{immediate:true})
onBeforeUnmount(()=>{dialog.value?.close();trigger?.focus({preventScroll:true})})
</script>
<template>
 <dialog ref="dialog" class="photo-viewer" aria-label="Просмотр фотографий" @cancel.prevent="dismiss" @keydown="keydown" @click.self="dismiss">
  <header class="viewer-header"><strong>{{title}}</strong><span role="status">{{index+1}} / {{images.length}}</span><button ref="closeButton" type="button" class="viewer-control" aria-label="Закрыть просмотр" title="Закрыть (Esc)" @click="dismiss"><Icon name="close"/></button></header>
  <div class="viewer-body" :class="{zoomed:zoom&&!panorama,'viewer-panorama':panorama}">
   <Suspense v-if="open&&canPanorama&&panorama&&currentMedia"><PanoramaViewer :key="currentMedia.id" :src="currentMedia.full_url" :alt="title" :private="private"/><template #fallback><p role="status">Загружаем просмотр панорамы…</p></template></Suspense><MediaVideo v-else-if="open&&images[index]&&isVideo(images[index])" :key="images[index]!.id" :media="images[index]!" :private="private" :active="open"/><Photo v-else-if="open" :src="images[index]?.full_url||images[index]?.preview_url" :alt="title+' · кадр '+(index+1)" loading="eager"/>
  </div>
  <footer class="viewer-controls">
   <button v-if="images.length>1" type="button" class="viewer-control" aria-label="Предыдущий кадр" @click="shift(-1)">←</button>
   <button v-if="canPanorama" type="button" class="viewer-control viewer-zoom" :aria-pressed="panorama" @click="panorama=!panorama;zoom=false">{{panorama?'Плоское фото':'Панорама 360°'}}</button>
   <button v-if="!isVideo(images[index])&&!panorama" type="button" class="viewer-control viewer-zoom" :aria-pressed="zoom" @click="zoom=!zoom">{{zoom?'По размеру экрана':'Увеличить 2×'}}</button>
   <button v-if="images.length>1" type="button" class="viewer-control" aria-label="Следующий кадр" @click="shift(1)">→</button>
  </footer>
 </dialog>
</template>
<style scoped>
.photo-viewer{padding:0;border:1px solid #ffffff24;background:#141417;color:#fff;max-width:96vw;max-height:94dvh;width:min(1200px,96vw);height:94dvh;border-radius:20px;overflow:hidden}
.photo-viewer[open]{display:flex;flex-direction:column}
.photo-viewer::backdrop{background:#08080bdd;backdrop-filter:blur(8px)}
.viewer-header,.viewer-controls{display:flex;align-items:center;gap:12px;padding:8px 14px;min-height:60px;background:#1f2025}
.viewer-header strong{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1}
.viewer-header span{white-space:nowrap;color:#e3e1e9;font-size:13px}
.viewer-body{flex:1;min-height:0;display:grid;place-items:center;overflow:auto;overscroll-behavior:contain}
.viewer-body :deep(img){width:100%;height:100%;max-height:100%;object-fit:contain}
.viewer-body.viewer-panorama{display:block;overflow:hidden}.viewer-body.zoomed{display:block}
.viewer-body.zoomed :deep(img){width:200%;height:200%;max-width:none;max-height:none;object-fit:contain}
.viewer-controls{justify-content:center;flex-wrap:wrap}
.viewer-control{min-width:44px;min-height:44px;border:1px solid #ffffff30;background:#292a31;color:#fff;border-radius:12px;display:inline-flex;align-items:center;justify-content:center;font-size:20px}
.viewer-zoom{font-size:14px;padding:0 12px}
@media(max-width:680px){.photo-viewer{width:100vw;height:100dvh;max-width:100vw;max-height:100dvh;border-radius:0}.viewer-header,.viewer-controls{padding:8px 10px}.viewer-controls{padding-bottom:max(8px,env(safe-area-inset-bottom))}}
@media(prefers-reduced-motion:reduce){.photo-viewer::backdrop{backdrop-filter:none}}
</style>

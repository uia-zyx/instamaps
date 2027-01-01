<script setup lang="ts">
import {nextTick,onBeforeUnmount,ref,watch} from 'vue'
import {auth,type Media,errorText} from '../api'
import {privateVideo} from '../media-api'
const props=defineProps<{media:Media}>()
const src=ref(''),busy=ref(false),error=ref(''),player=ref<HTMLVideoElement>(),playing=ref(false)
let controller:AbortController|undefined
function reset(){controller?.abort();controller=undefined;player.value?.pause();if(src.value)URL.revokeObjectURL(src.value);src.value='';busy.value=false;playing.value=false;error.value=''}
watch(()=>[props.media.id,auth.token],reset)
onBeforeUnmount(reset)
async function play(){
 if(busy.value)return
 if(src.value){if(player.value?.paused)void player.value.play().catch(()=>{});else player.value?.pause();return}
 busy.value=true;error.value='';const active=new AbortController();controller=active
 try{
  const url=await privateVideo(props.media.video_url||props.media.full_url,active.signal)
  if(active.signal.aborted||controller!==active){URL.revokeObjectURL(url);return}src.value=url
  await nextTick();if(!active.signal.aborted)void player.value?.play().catch(()=>{})
 }catch(e){if(!active.signal.aborted)error.value=errorText(e)}
 finally{if(controller===active)busy.value=false}
}
const length=()=>Math.max(1,Math.ceil((props.media.duration_ms||0)/1000))
</script>
<template>
 <div class="video-note-bubble">
  <div class="video-note-circle">
   <video v-if="src" ref="player" :src="src" playsinline preload="metadata" @play="playing=true" @pause="playing=false" @ended="playing=false" aria-label="Круглое видеосообщение" @click="play"/>
   <button v-else class="video-note-play" type="button" aria-label="Загрузить и воспроизвести видеосообщение" :disabled="busy" @click="play"><span>{{busy?'…':'▶'}}</span></button>
   <button v-if="src&&!playing" type="button" class="video-note-play-overlay" aria-label="Воспроизвести" @click="play">▶</button>
  </div>
  <div class="video-note-playback"><button v-if="src" type="button" class="text-btn" :aria-label="playing?'Пауза':'Воспроизвести'" @click="play">{{playing?'Пауза':'Воспроизвести'}}</button><span>{{length()}} сек.</span></div>
  <small v-if="error" role="alert">{{error}}</small>
 </div>
</template>

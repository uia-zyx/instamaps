<script setup lang="ts">
import {ref,watch,onBeforeUnmount} from 'vue'
import {mediaURL,type Media,errorText} from '../api'
import {privateVideo} from '../media-api'
const props=defineProps<{media:Media;private?:boolean;active?:boolean}>()
const source=ref(''),error=ref(''),loading=ref(false)
let ctrl:AbortController|undefined,seq=0,blob=''
function clean(){seq++;ctrl?.abort();if(blob)URL.revokeObjectURL(blob);blob='';source.value='';loading.value=false;error.value=''}
async function load(){clean();if(props.active===false)return;const path=props.media.video_url||props.media.full_url;if(!path){error.value='Видео недоступно';return}
 if(!props.private){source.value=mediaURL(path);return}
 const n=seq;ctrl=new AbortController();loading.value=true
 try{const result=await privateVideo(path,ctrl.signal);if(n!==seq){URL.revokeObjectURL(result);return};blob=result;source.value=result}catch(e){if(n===seq)error.value=errorText(e)}finally{if(n===seq)loading.value=false}
}
watch(()=>[props.media.id,props.private,props.active],load,{immediate:true})
onBeforeUnmount(clean)
</script>
<template><div class="media-video"><video v-if="source" :src="source" :poster="private?undefined:mediaURL(media.preview_url)" controls playsinline preload="metadata" aria-label="Видеозапись" @error="error='Не удалось воспроизвести видео'"/><p v-if="loading" role="status">Загружаем закрытое видео…</p><p v-if="error" role="alert">{{error}} <button type="button" class="button secondary" @click="load">Повторить</button></p></div></template>
<style scoped>
.media-video{width:100%;height:100%;min-height:180px;display:grid;place-items:center;background:#101014}.media-video video{width:100%;height:100%;max-height:70dvh;object-fit:contain}.media-video p{padding:1rem;text-align:center;color:#fff}
</style>

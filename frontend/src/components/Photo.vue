<script setup lang="ts">
import {computed,onBeforeUnmount,ref,watch} from 'vue'
import {mediaURL,privateMedia} from '../api'
import Icon from './Icon.vue'
const props=defineProps<{src?:string;alt:string;loading?:'lazy'|'eager'}>()
const retry=ref(''),failed=ref(false)
let ctrl:AbortController|undefined
let generation=0
function cleanup(){generation++;ctrl?.abort();if(retry.value)URL.revokeObjectURL(retry.value);retry.value='';failed.value=false}
watch(()=>props.src,cleanup)
onBeforeUnmount(cleanup)
const src=computed(()=>retry.value||mediaURL(props.src))
async function onError(){
  if(retry.value||!props.src){failed.value=true;return}
  const current=++generation
  ctrl?.abort();ctrl=new AbortController()
  try{const result=await privateMedia(props.src,ctrl.signal);if(current!==generation){if(result)URL.revokeObjectURL(result);return};if(result)retry.value=result;else failed.value=true}
  catch{if(current===generation)failed.value=true}
}
</script>
<template><img v-if="src&&!failed" :src="src" :alt="alt" :loading="loading||'lazy'" decoding="async" @error="onError"><span v-else class="photo-placeholder" :aria-label="alt" role="img"><Icon name="image" :size="30"/><span>Нет изображения</span></span></template>

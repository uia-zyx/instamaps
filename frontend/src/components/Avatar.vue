<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {mediaURL} from '../api'
const props=defineProps<{name?:string,url?:string,size?:number}>()
const failed=ref(false)
watch(()=>props.url,()=>failed.value=false)
const initials=computed(()=>props.name?.trim().slice(0,2).toUpperCase()||'ID')
const hue=computed(()=>Array.from(props.name||'InstaMaps').reduce((n,c)=>n+c.charCodeAt(0),0)%360)
</script>
<template><span class="avatar" :style="{width:(size||40)+'px',height:(size||40)+'px',backgroundColor:'hsl('+hue+' 25% 80%)',color:'hsl('+hue+' 33% 24%)'}"><img v-if="url&&!failed" :src="mediaURL(url)" alt="" @error="failed=true"><span v-else>{{initials}}</span></span></template>

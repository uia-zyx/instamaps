<script setup lang="ts">
import {computed,onMounted,ref,nextTick,watch} from 'vue'
import {useRoute} from 'vue-router'
import {usePosts} from '../usePosts'
import MapCanvas from '../components/MapCanvas.vue'
import StatePanel from '../components/StatePanel.vue'
import Icon from '../components/Icon.vue'
import Photo from '../components/Photo.vue'
const route=useRoute()
const {posts,loading,error,total,load,retry,hasMore,more}=usePosts(100)
const bounds=ref(''),bboxUsed=ref(''),selected=ref<number|null>(null),canvas=ref<InstanceType<typeof MapCanvas>>()
const located=computed(()=>posts.value.filter(p=>p.location?.coordinates?.length===2))
const active=computed(()=>located.value.find(p=>p.id===selected.value))
const q=ref('')
onMounted(async()=>{await load();await nextTick();canvas.value?.fit();const id=Number(route.query.post);if(id>0&&located.value.find(p=>p.id===id))selected.value=id})
watch(()=>selected.value,id=>{if(id&&!located.value.find(p=>p.id===id))selected.value=null})
async function searchArea(){if(!bounds.value)return;bboxUsed.value=bounds.value;selected.value=null;await load({title:q.value.trim(),bbox:bboxUsed.value})}
async function reset(){bboxUsed.value='';selected.value=null;q.value='';await load();await nextTick();canvas.value?.fit()}
</script>
<template>
 <section class="page-section map-page">
  <div class="page-heading map-heading"><div><p class="overline">Карта мира</p><h1>Новые места<span class="accent">.</span></h1><p class="lead">Выберите точку или найдите фотографии в видимой области.</p></div><button class="button secondary" @click="reset"><Icon name="globe" :size="18"/>Все места</button></div>
  <div class="map-layout">
   <div class="map-main">
    <MapCanvas ref="canvas" :posts="located" :selected="selected" @bounds="bounds=$event" @select="selected=$event"/>
    <form class="map-toolbar" @submit.prevent="searchArea"><Icon name="search" :size="20"/><input v-model="q" aria-label="Фильтр фотографий на карте" placeholder="Фильтр по названию"><button class="button primary" :disabled="loading||!bounds">Искать здесь</button></form>
    <div v-if="active" class="map-selected">
     <Photo :src="active.images?.[0]?.thumb_url" :alt="active.title"/>
     <div><strong>{{active.title}}</strong><small>{{active.place_name||active.location?.coordinates.map(n=>n.toFixed(3)).join(', ')}}</small><RouterLink :to="{name:'post',params:{id:active.id}}" class="inline-link">Открыть <Icon name="arrow" :size="15"/></RouterLink></div>
     <button class="icon-btn" aria-label="Закрыть" @click="selected=null"><Icon name="close"/></button>
    </div>
   </div>
   <aside class="map-results"><div class="section-header"><div><p class="overline">Геопривязка</p><h2>Фотографии</h2></div><span class="muted small">{{located.length}}<span v-if="total>posts.length">+</span></span></div>
    <StatePanel :loading="loading&&!located.length" :empty="!loading&&!error&&!located.length" :error="error" title="Нет отметок" description="Попробуйте другую область или добавьте фото с местоположением." @retry="retry"/>
    <div v-for="post in located" :key="post.id" class="map-list-item" :class="{selected:post.id===selected}">
     <button class="map-result-button" :aria-pressed="post.id===selected" @click="selected=post.id"><Photo :src="post.images?.[0]?.thumb_url || post.images?.[0]?.preview_url" :alt="post.title"/><span><strong>{{post.title}}</strong><small><Icon name="location" :size="14"/>{{post.place_name||'Место на карте'}}</small></span></button><RouterLink :to="{name:'post',params:{id:post.id}}" class="icon-btn" :aria-label="'Открыть '+post.title"><Icon name="chevron" :size="19"/></RouterLink>
    </div><button v-if="hasMore" class="button secondary wide" :disabled="loading" @click="more">Показать ещё</button>
   </aside>
  </div>
 </section>
</template>

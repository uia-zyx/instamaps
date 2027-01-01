<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {usePosts} from '../usePosts'
import PostCard from '../components/PostCard.vue'
import StatePanel from '../components/StatePanel.vue'
import Icon from '../components/Icon.vue'
const route=useRoute(),router=useRouter()
const q=ref(''),query=computed(()=>typeof route.query.q==='string'?route.query.q:'')
const {posts,loading,error,total,hasMore,load,update,more,retry}=usePosts()
watch(query,v=>{q.value=v;load({title:v})},{immediate:true})
function submit(){router.push({name:'search',query:{q:q.value.trim()||undefined}})}
</script>
<template>
 <section class="page-section">
  <div class="page-heading"><p class="overline">Исследуй</p><h1>Найти вдохновение<span class="accent">.</span></h1><p class="lead">Поиск по названию, описанию, месту и тегам.</p></div>
  <form class="search-panel" role="search" @submit.prevent="submit"><Icon name="search" :size="24"/><input v-model="q" placeholder="Например, горы или Петербург" aria-label="Поисковый запрос" maxlength="120"><button class="button primary" type="submit">Найти</button></form>
  <div class="section-header"><h2>{{query?'Результаты поиска':'Все фотографии'}}</h2><span v-if="!loading&&!error" class="muted small">Найдено: {{total}}</span></div>
  <StatePanel :loading="loading&&!posts.length" :empty="!error&&!loading&&!posts.length" :error="error&&!posts.length?error:undefined" title="Ничего не найдено" description="Попробуйте другой запрос." @retry="retry"/>
  <div class="post-grid search-grid"><PostCard v-for="post in posts" :key="post.id" :post="post" @updated="update"/></div>
  <p v-if="error&&posts.length" class="inline-error">{{error}}</p>
  <div v-if="hasMore" class="load-more"><button class="button secondary" :disabled="loading" @click="more">{{loading?'Загрузка…':'Показать ещё'}}</button></div>
 </section>
</template>

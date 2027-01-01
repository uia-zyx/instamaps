<script setup lang="ts">
import {computed,onMounted,watch} from 'vue'
import {auth} from '../api'
import {usePosts} from '../usePosts'
import PostCard from '../components/PostCard.vue'
import StatePanel from '../components/StatePanel.vue'
import Icon from '../components/Icon.vue'
const {posts,loading,error,total,hasMore,load,update,more,retry}=usePosts(18,true)
onMounted(()=>load())
watch(()=>auth.user?.id,()=>load())
const tags=computed(()=>{const counts=new Map<string,number>();for(const post of posts.value)for(const tag of post.tags||[])counts.set(tag,(counts.get(tag)||0)+1);return [...counts.entries()].sort((a,b)=>b[1]-a[1]).slice(0,5).map(x=>x[0])})
</script>
<template>
 <div class="feed-page photo-feed">
  <header class="photo-hero">
   <h1>Творчество<br><span>находится здесь</span></h1>
   <p>Открывай новые места. Делись своим взглядом на мир.</p>
   <nav class="photo-discover" aria-label="Быстрые действия">
    <RouterLink class="glass-pill" :to="{name:'map'}"><Icon name="map" :size="17"/> Карта фотографий</RouterLink>
    <RouterLink class="glass-pill" :to="{name:'publish'}"><Icon name="plus" :size="17"/> Добавить пост</RouterLink>
   </nav>
  </header>
  <section class="feed-main">
   <div class="section-header compact-heading"><h2>Последние кадры</h2><span v-if="!loading&&!error" class="muted small">{{total}} публикаций</span></div>
   <div class="photo-topics" v-if="tags.length" aria-label="Темы фотографий"><RouterLink v-for="tag in tags" :key="tag" :to="{name:'search',query:{q:tag}}">#{{tag}}</RouterLink></div>
   <StatePanel :loading="loading&&!posts.length" :error="error&&!posts.length?error:undefined" :empty="!loading&&!error&&!posts.length" title="Первый кадр за вами" description="Добавьте фотографию, чтобы начать новую историю." @retry="retry"><RouterLink class="button primary" :to="{name:'publish'}">Создать публикацию</RouterLink></StatePanel>
   <div v-if="posts.length" class="post-grid"><PostCard v-for="post in posts" :key="post.id" :post="post" @updated="update"/></div>
   <div v-if="error&&posts.length" class="inline-error" role="alert">{{error}} <button class="text-btn" @click="more">Повторить</button></div>
   <div v-if="hasMore" class="load-more"><button class="button secondary glass-pill" :disabled="loading" @click="more">{{loading?'Загрузка…':'Показать ещё'}}</button></div>
  </section>
 </div>
</template>

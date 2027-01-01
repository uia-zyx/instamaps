<script setup lang="ts">
import {computed,onMounted,watch} from 'vue'
import {auth} from '../api'
import {usePosts} from '../usePosts'
import PostCard from '../components/PostCard.vue'
import StatePanel from '../components/StatePanel.vue'
import Icon from '../components/Icon.vue'
const {posts,loading,error,total,hasMore,load,update,more,retry}=usePosts()
onMounted(()=>load())
watch(()=>auth.user?.id,()=>load())
const tags=computed(()=>{const counts=new Map<string,number>();for(const post of posts.value)for(const tag of post.tags||[])counts.set(tag,(counts.get(tag)||0)+1);return [...counts.entries()].sort((a,b)=>b[1]-a[1]).slice(0,6)})
const places=computed(()=>{const rows=new Map<string,number>();for(const p of posts.value)if(p.location&&p.place_name)rows.set(p.place_name,(rows.get(p.place_name)||0)+1);return [...rows.entries()].sort((a,b)=>b[1]-a[1]).slice(0,4)})
</script>
<template>
 <div class="feed-page">
  <section class="feed-intro">
   <div><p class="overline"><span class="status-dot"></span>Фотосообщество</p><h1>Мир в твоём<br class="hero-break"> объективе<span class="accent">.</span></h1><p class="lead">Открывай новые места, делись своими кадрами и находи истории рядом.</p><RouterLink :to="{name:'map'}" class="button primary">Исследовать карту <Icon name="arrow" :size="18"/></RouterLink></div>
   <div class="hero-graphic" aria-hidden="true"><div class="hero-orbit orbit-1"></div><div class="hero-orbit orbit-2"></div><div class="hero-orbit orbit-3"></div><div class="hero-route"></div><span class="hero-pin pin-one"><Icon name="location" :size="40"/></span><span class="hero-pin pin-two"><Icon name="camera" :size="26"/></span><span class="hero-cross">+</span><span class="hero-caption">51° 30′ N<br>00° 07′ W</span></div>
  </section>
  <div class="feed-layout">
   <section class="feed-main">
    <div class="section-header"><div><p class="overline">Свежее</p><h2>Последние кадры</h2></div><span v-if="!loading&&!error" class="muted small">{{total}} публикаций</span></div>
    <StatePanel :loading="loading&&!posts.length" :error="error&&!posts.length?error:undefined" :empty="!loading&&!error&&!posts.length" title="Первый кадр за вами" description="Добавьте фотографию, чтобы начать новую историю." @retry="retry"><RouterLink class="button primary" :to="{name:'publish'}">Создать публикацию</RouterLink></StatePanel>
    <div v-if="posts.length" class="post-grid"><PostCard v-for="post in posts" :key="post.id" :post="post" @updated="update"/></div>
    <div v-if="error&&posts.length" class="inline-error" role="alert">{{error}} <button class="text-btn" @click="more">Повторить</button></div>
    <div v-if="hasMore" class="load-more"><button class="button secondary" :disabled="loading" @click="more">{{loading?'Загрузка…':'Показать ещё'}}</button></div>
   </section>
   <aside class="feed-aside">
    <div class="aside-card location-card"><span class="aside-icon"><Icon name="map" :size="24"/></span><h3>Фотографии на карте</h3><p>Один снимок может рассказать целую историю о месте.</p><RouterLink :to="{name:'map'}" class="inline-link">Открыть карту <Icon name="arrow" :size="17"/></RouterLink><div class="mini-map" aria-hidden="true"><i></i><i></i><i></i><i></i><span>●</span></div></div>
    <div v-if="tags.length" class="aside-card"><div class="aside-card-title"><Icon name="search" :size="18"/><h3>Темы в ленте</h3></div><RouterLink v-for="[tag,count] in tags" :key="tag" :to="{name:'search',query:{q:tag}}" class="tag-row"><span>#{{tag}}</span><small>{{count}}</small></RouterLink></div>
    <div v-if="places.length" class="aside-card"><div class="aside-card-title"><Icon name="location" :size="18"/><h3>Места в ленте</h3></div><RouterLink v-for="[place,count] in places" :key="place" :to="{name:'search',query:{q:place}}" class="tag-row"><span>{{place}}</span><small>{{count}}</small></RouterLink></div>
    <div class="aside-footer">InstaMaps <span>·</span> Фото с геопривязкой</div>
   </aside>
  </div>
 </div>
</template>

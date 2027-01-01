<script setup lang="ts">
import {computed,watch} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {auth} from '../api'
import {usePosts} from '../usePosts'
import PostCard from '../components/PostCard.vue'
import StatePanel from '../components/StatePanel.vue'
import Icon from '../components/Icon.vue'
const {posts,loading,error,total,hasMore,load,update,more,retry,clear}=usePosts(18,true)
const route=useRoute(),router=useRouter()
const following=computed(()=>route.query.following==='true')
const guestFollowing=computed(()=>following.value&&!auth.user)
watch([following,()=>auth.user?.id],()=>{if(guestFollowing.value){clear();return}void load(following.value?{following:true}:{})},{immediate:true})
function selectFeed(next:boolean){if(next&&!auth.user){void router.push({name:'auth',query:{next:'/feed?following=true'}});return}void router.push({name:'feed',query:next?{following:'true'}:{}})}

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
   <div class="section-header compact-heading feed-mode-heading"><h2>{{following?'Подписки':'Последние кадры'}}</h2><span v-if="!guestFollowing&&!loading&&!error" class="muted small" role="status">{{total}} публикаций</span></div>
   <div class="segmented feed-mode" role="group" aria-label="Тип ленты"><button :class="{active:!following}" :aria-pressed="!following" @click="selectFeed(false)">Все</button><button :class="{active:following}" :aria-pressed="following" @click="selectFeed(true)">Подписки</button></div>
   <StatePanel kind="profile" v-if="guestFollowing" :empty="true" title="Ваша лента подписок" description="Войдите, чтобы видеть только публикации авторов, на которых подписаны."><RouterLink :to="{name:'auth',query:{next:'/feed?following=true'}}" class="button primary">Войти</RouterLink></StatePanel>
   <template v-else>
   <div class="photo-topics" v-if="tags.length" aria-label="Темы фотографий"><RouterLink v-for="tag in tags" :key="tag" :to="{name:'search',query:{q:tag}}">#{{tag}}</RouterLink></div>
   <StatePanel kind="feed" :loading="loading&&!posts.length" :error="error&&!posts.length?error:undefined" :empty="!loading&&!error&&!posts.length" :title="following?'Здесь пока нет публикаций':'Первый кадр за вами'" :description="following?'Подпишитесь на авторов, чтобы видеть новые фотографии здесь.':'Добавьте фотографию, чтобы начать новую историю.'" @retry="retry"><button v-if="following" class="button primary" @click="selectFeed(false)">Найти авторов в ленте</button><RouterLink v-else class="button primary" :to="{name:'publish'}">Создать публикацию</RouterLink></StatePanel>
   <div v-if="posts.length" class="post-grid"><PostCard v-for="post in posts" :key="post.id" :post="post" @updated="update"/></div>
   <div v-if="error&&posts.length" class="inline-error" role="alert">{{error}} <button class="text-btn" @click="more">Повторить</button></div>
   <div v-if="hasMore" class="load-more"><button class="button secondary glass-pill" :disabled="loading" @click="more">{{loading?'Загрузка…':'Показать ещё'}}</button></div>
   </template>
  </section>
 </div>
</template>

<style scoped>
.feed-mode{margin:0 0 16px;max-width:320px;}
.feed-mode button{min-height:44px;}
.feed-mode-heading{margin-bottom:10px;}
</style>

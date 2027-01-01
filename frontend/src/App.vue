<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,ref,watch} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {auth,logout} from './api'
import Icon from './components/Icon.vue'
import Avatar from './components/Avatar.vue'
import {startMessaging,unreadMessages} from './messenger'
import {handoffSmartSearch} from './intelligence-search'
import {startNotifications,unreadNotifications} from './notifications'
const route=useRoute(),router=useRouter()
const dark=ref(localStorage.getItem('instamaps.theme')!=='light')
const stopMessaging=startMessaging()
const stopNotifications=startNotifications()
onBeforeUnmount(()=>{stopMessaging();stopNotifications()})
const unreadLabel=computed(()=>unreadMessages.value>99?'99+':String(unreadMessages.value))
watch(dark,value=>{document.documentElement.dataset.theme=value?'dark':'light';localStorage.setItem('instamaps.theme',value?'dark':'light')},{immediate:true})
const nav=[
 {name:'feed',label:'Лента',icon:'home'},
 {name:'search',label:'Поиск',icon:'search'},
 {name:'map',label:'Карта',icon:'map'},
 {name:'messages',label:'Сообщения',icon:'comment'},
 {name:'profile',label:'Профиль',icon:'user'},
]
const search=ref('')
watch(()=>route.query.q,q=>{search.value=typeof q==='string'?q:''},{immediate:true})
const submitSearch=()=>{handoffSmartSearch(search.value.trim());search.value='';return router.push({name:'search'})}
const content=ref<HTMLElement>()
watch(()=>route.path,async(_,previous)=>{if(!previous||previous==='/'||route.name==='map'||route.name==='messages'||route.hash)return;await nextTick();content.value?.focus({preventScroll:true})})
const title=computed(()=>String(route.meta.title||'InstaMaps'))
function signOut(){logout();router.push({name:'feed'})}
</script>
<template>
 <div class="shell">
  <a class="skip-link" href="#content" @click.prevent="content?.focus();content?.scrollIntoView()">Перейти к содержимому</a>
  <aside class="sidebar">
   <RouterLink class="brand" to="/feed"><img src="/icon.svg" width="42" height="42" alt=""><span>Insta<span class="brand-accent">Maps</span><small>Места. Люди. Истории.</small></span></RouterLink>
   <nav class="nav-group" aria-label="Основная навигация">
    <span class="overline nav-label">Обзор</span>
    <RouterLink v-for="item in nav" :key="item.name" :to="{name:item.name}" class="nav-item" :title="item.label" :aria-label="item.name==='messages'&&unreadMessages?item.label+', непрочитанных '+unreadMessages:item.label" :class="{active:route.name===item.name}" :aria-current="route.name===item.name?'page':undefined"><Icon :name="item.icon"/>{{item.label}}<span v-if="item.name==='messages'&&unreadMessages>0" class="nav-unread" :aria-label="'Непрочитанных '+unreadMessages">{{unreadLabel}}</span></RouterLink>
   </nav>
   <RouterLink :to="{name:'publish'}" class="button primary publish-nav" aria-label="Новая публикация" title="Новая публикация"><Icon name="plus"/>Новая публикация</RouterLink>
   <div class="side-spacer"></div>
   <div class="side-foot">
    <button class="nav-item theme-button" :title="dark?'Светлая тема':'Тёмная тема'" @click="dark=!dark"><Icon :name="dark?'sun':'moon'"/>{{dark?'Светлая тема':'Тёмная тема'}}</button>
    <div v-if="auth.user" class="sidebar-account"><RouterLink :to="{name:'profile'}" class="author"><Avatar :name="auth.user.username" :url="auth.user.avatar_url"/><span><strong>{{auth.user.username}}</strong><small>Мой профиль</small></span></RouterLink><button class="icon-btn" title="Выйти" aria-label="Выйти" @click="signOut"><Icon name="logout" :size="19"/></button></div>
    <RouterLink v-else to="/auth" class="button secondary login-nav"><Icon name="user" :size="19"/>Войти</RouterLink>
   </div>
  </aside>
  <div class="workspace">
   <header class="topbar">
    <RouterLink class="mobile-brand" to="/feed"><img src="/icon.svg" width="34" height="34" alt=""><b>InstaMaps</b></RouterLink>
    <span class="topbar-title">{{title}}</span>
    <form class="global-search" role="search" @submit.prevent="submitSearch"><Icon name="search" :size="20"/><input v-model="search" aria-label="Поиск фотографий" placeholder="Поиск фотографий и мест…" maxlength="120"><button v-if="search" type="submit" class="icon-btn" aria-label="Найти"><Icon name="arrow" :size="19"/></button></form>
    <div class="header-end"><RouterLink v-if="auth.user" :to="{name:'notifications'}" class="icon-btn notification-bell" :aria-label="'Уведомления'+(unreadNotifications?', непрочитанных '+unreadNotifications:'')" title="Уведомления" :aria-current="route.name==='notifications'?'page':undefined"><Icon name="bell"/><span v-if="unreadNotifications" aria-hidden="true" class="notification-bell-count">{{unreadNotifications>99?'99+':unreadNotifications}}</span></RouterLink><button class="icon-btn mobile-theme" :aria-label="dark?'Светлая тема':'Тёмная тема'" @click="dark=!dark"><Icon :name="dark?'sun':'moon'"/></button><RouterLink v-if="auth.user" to="/profile" class="top-avatar" aria-label="Мой профиль"><Avatar :name="auth.user.username" :url="auth.user.avatar_url" :size="37"/></RouterLink><RouterLink v-else class="top-login" to="/auth">Войти <Icon name="arrow" :size="17"/></RouterLink></div>
   </header>
   <main ref="content" class="main-content" id="content" tabindex="-1"><RouterView/></main>
  </div>
  <nav class="mobile-nav with-messages" aria-label="Навигация">
   <RouterLink v-for="item in nav.slice(0,4)" :key="item.name" :to="{name:item.name}" :class="{active:route.name===item.name}" :aria-label="item.name==='messages'&&unreadMessages?item.label+', непрочитанных '+unreadMessages:item.label" :aria-current="route.name===item.name?'page':undefined"><Icon :name="item.icon"/><small>{{item.label}}</small><span v-if="item.name==='messages'&&unreadMessages>0" class="nav-unread" :aria-label="'Непрочитанных '+unreadMessages">{{unreadLabel}}</span></RouterLink>
   <RouterLink :to="{name:'publish'}" :class="{active:route.name==='publish'}" aria-label="Добавить публикацию" :aria-current="route.name==='publish'?'page':undefined"><Icon name="plus"/><small>Добавить</small></RouterLink>
   <RouterLink :to="{name:'profile'}" :class="{active:route.name==='profile'}" aria-label="Профиль" :aria-current="route.name==='profile'?'page':undefined"><Icon name="user"/><small>Профиль</small></RouterLink>
  </nav>
 </div>
</template>

<style>
/* Keep the keyboard-only escape hatch out of fullscreen/long-page captures until focused. */
.skip-link:not(:focus){clip-path:inset(50%);pointer-events:none;}
.nav-item,.mobile-nav>a{position:relative}
.notification-bell{position:relative;width:44px;height:44px;min-width:44px;flex:none;}
.notification-bell[aria-current=page]{background:var(--accent-soft);color:var(--accent);}
.notification-bell-count{position:absolute;top:2px;right:0;min-width:17px;height:17px;padding:0 4px;display:grid;place-items:center;background:#b13f83;color:white;border-radius:20px;font-size:10px;font-weight:700;line-height:1;border:1px solid var(--surface);}

.nav-unread{background:#d85fa8;color:#fff;border-radius:20px;min-width:19px;height:19px;display:inline-grid;place-items:center;padding:0 5px;line-height:1;font-size:10px;font-weight:750;margin-left:auto;flex:none}
@media(max-width:930px){.sidebar .nav-unread{position:absolute;top:3px;right:2px}}
@media(max-width:680px){.mobile-nav.with-messages{grid-template-columns:repeat(6,minmax(0,1fr))}.mobile-nav.with-messages a small{font-size:9px}.mobile-nav .nav-unread{position:absolute;top:0;right:4px;min-width:17px;height:17px;font-size:9px;padding:0 4px}}
</style>

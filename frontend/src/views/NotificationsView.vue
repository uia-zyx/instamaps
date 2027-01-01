<script setup lang="ts">
import {computed,onMounted,onBeforeUnmount} from 'vue'
import {auth,formatDate} from '../api'
import {notifications,unreadNotifications,notificationLoading,notificationHasMore,notificationError,notificationMarking,enterNotifications,refreshNotifications,moreNotifications,markNotificationsRead,type NotificationItem} from '../notifications'
import Icon from '../components/Icon.vue'
import Avatar from '../components/Avatar.vue'
import StatePanel from '../components/StatePanel.vue'
let leave:()=>void
onMounted(()=>{leave=enterNotifications()})
onBeforeUnmount(()=>leave?.())
const pending=computed(()=>notificationLoading.value||notificationMarking.value)
function description(item:NotificationItem){switch(item.kind){case 'follow':return 'подписался на ваш профиль';case 'like':return 'оценил вашу фотографию';case 'comment':return 'прокомментировал вашу публикацию'}}
function target(item:NotificationItem){return item.kind==='follow'||!item.post_id?{name:'profile',params:{id:item.actor.id}}:{name:'post',params:{id:item.post_id},hash:item.kind==='comment'?'#comments':undefined}}
function date(raw:string){const value=new Date(raw);if(!Number.isFinite(value.valueOf()))return '';return new Intl.DateTimeFormat('ru-RU',{hour:'2-digit',minute:'2-digit',day:'numeric',month:'short',year:'numeric'}).format(value)}
</script>
<template>
 <section class="page-section notifications-page">
  <header class="notification-heading"><div><p class="overline">Ваши события</p><h1>Уведомления<span class="accent">.</span></h1><p class="muted">Подписки, реакции и комментарии к вашим фотографиям.</p></div><div class="notification-tools"><button class="button secondary" :disabled="pending" @click="refreshNotifications"><Icon name="arrow" :size="17"/>Обновить</button><button v-if="unreadNotifications" class="button primary" :disabled="pending" @click="markNotificationsRead()"><Icon name="check" :size="17"/>Прочитать все</button></div></header>
  <StatePanel kind="profile" v-if="!auth.user" :empty="true" title="Войдите в аккаунт" description="Уведомления доступны только владельцу профиля."><RouterLink :to="{name:'auth',query:{next:'/notifications'}}" class="button primary">Войти</RouterLink></StatePanel>
  <template v-else>
   <p v-if="unreadNotifications!==null" class="notification-count muted small" role="status">{{unreadNotifications?'Непрочитанных: '+unreadNotifications:'Все уведомления прочитаны'}}</p>
   <StatePanel kind="notifications" :loading="notificationLoading&&!notifications.length" :error="notificationError&&!notifications.length?notificationError:undefined" :empty="!notificationLoading&&!notificationError&&!notifications.length" title="Пока нет уведомлений" description="Здесь появятся реакции, подписки и комментарии." @retry="refreshNotifications"/>
   <ul v-if="notifications.length" class="notification-list" aria-label="События">
    <li v-for="item in notifications" :key="item.id" class="notification-row" :class="{unread:!item.read_at}">
     <RouterLink :to="{name:'profile',params:{id:item.actor.id}}" class="notification-avatar" :aria-label="'Профиль '+item.actor.username"><Avatar :name="item.actor.username" :url="item.actor.avatar_url||undefined" :size="46"/></RouterLink>
     <RouterLink :to="target(item)" class="notification-content"><span><strong>{{item.actor.username}}</strong> {{description(item)}}</span><time :datetime="item.created_at">{{date(item.created_at)||formatDate(item.created_at)}}</time></RouterLink>
     <div class="notification-state"><span v-if="!item.read_at" class="notification-unread-dot" aria-label="Непрочитано"></span><Icon :name="item.kind==='follow'?'user':item.kind==='like'?'heart':'comment'" :size="19"/><button v-if="!item.read_at" class="icon-btn notification-read" :disabled="pending" :aria-label="'Прочитать это и более ранние уведомления: '+item.actor.username" title="Прочитать это и более ранние" @click="markNotificationsRead(item.id)"><Icon name="check" :size="17"/></button></div>
    </li>
   </ul>
   <p v-if="notificationError&&notifications.length" class="inline-error" role="alert">{{notificationError}} <button class="text-btn" :disabled="pending" @click="refreshNotifications">Повторить</button></p>
   <div v-if="notificationHasMore" class="load-more"><button class="button secondary glass-pill" :disabled="pending" @click="moreNotifications">{{notificationLoading?'Загрузка…':'Показать ещё'}}</button></div>
  </template>
 </section>
</template>
<style scoped>
.notifications-page{max-width:820px}
.notification-heading{display:flex;align-items:flex-end;justify-content:space-between;gap:18px;margin-bottom:20px;flex-wrap:wrap}
.notification-heading h1{font-size:clamp(28px,4vw,47px);margin:5px 0}
.notification-heading p{margin-bottom:0}
.notification-tools{display:flex;gap:8px;flex-wrap:wrap}
.notification-tools .button{min-height:44px}
.notification-count{margin:10px 0}
.notification-list{display:flex;flex-direction:column;gap:7px;list-style:none;padding:0;margin:0;}
.notification-row{display:flex;align-items:center;gap:12px;padding:13px;border:1px solid var(--line);border-radius:16px;background:var(--surface);min-width:0;}
.notification-row.unread{background:var(--accent-soft);border-color:var(--accent);}
.notification-avatar{flex:none;min-width:44px;min-height:44px}
.notification-content{min-width:0;flex:1;display:flex;flex-direction:column;gap:4px;min-height:44px;justify-content:center;overflow-wrap:anywhere;font-size:14px;}
.notification-content time{font-size:12px;color:var(--muted)}
.notification-content:hover strong{text-decoration:underline}
.notification-state{display:flex;align-items:center;gap:8px;flex:none;color:var(--accent);}
.notification-read{min-width:44px;min-height:44px;color:var(--text);}
.notification-unread-dot{width:9px;height:9px;background:var(--accent);border-radius:100%;}
@media(max-width:680px){.notification-heading{align-items:flex-start;gap:12px}.notification-row{padding:10px;gap:8px}.notification-state{gap:4px}.notification-tools .button{font-size:12px}}
</style>

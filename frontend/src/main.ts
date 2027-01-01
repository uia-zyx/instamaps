import {createApp} from 'vue'
import {createRouter,createWebHistory,createWebHashHistory} from 'vue-router'
import App from './App.vue'
import FeedView from './views/FeedView.vue'
import {auth,restoreSession,nativeApp} from './api'
import './styles.css'
import './photo-theme.css'
import './native-shell.css'
import {installPhotoGlass} from './photo-theme'
// Lazy views/fetched cards do not have their final height on the first render.
function restoreScroll(position:{top?:number;left?:number},path:string){
  return new Promise<typeof position|false>(resolve=>{
    const start=performance.now()
    const check=()=>{
      if(router.currentRoute.value.fullPath!==path){resolve(false);return}
      if(document.documentElement.scrollHeight-window.innerHeight>=(position.top??0)-1||performance.now()-start>1800){resolve(position);return}
      requestAnimationFrame(check)
    }
    requestAnimationFrame(check)
  })
}
const router=createRouter({
  history:nativeApp?createWebHashHistory():createWebHistory(),
  scrollBehavior:(to,from,saved)=>saved ? restoreScroll(saved,to.fullPath) : (to.hash==='#comments'?{el:'#comments',top:80}:to.path===from.path?false:{top:0}),
  routes:[
    {path:'/',redirect:'/feed'},
    {path:'/feed',name:'feed',component:FeedView,meta:{title:'Лента'}},
    {path:'/search',name:'search',component:()=>import('./views/SearchView.vue'),meta:{title:'Поиск'}},
    {path:'/map',name:'map',component:()=>import('./views/MapView.vue'),meta:{title:'Карта'}},
    {path:'/messages',name:'messages',component:()=>import('./views/MessagesView.vue'),meta:{title:'Сообщения',private:true}},
    {path:'/notifications',name:'notifications',component:()=>import('./views/NotificationsView.vue'),meta:{title:'Уведомления',private:true}},
    {path:'/auth',name:'auth',component:()=>import('./views/AuthView.vue'),meta:{title:'Вход'}},
    {path:'/albums/:id',name:'album',component:()=>import('./views/AlbumView.vue'),meta:{title:'Альбом'}},
    {path:'/profile/:id?',name:'profile',component:()=>import('./views/ProfileView.vue'),meta:{title:'Профиль'}},
    {path:'/post/:id',name:'post',component:()=>import('./views/PostView.vue'),meta:{title:'Публикация'}},
    {path:'/publish',name:'publish',component:()=>import('./views/PublishView.vue'),meta:{title:'Новая публикация',private:true}},
    {path:'/post/:id/edit',name:'edit',component:()=>import('./views/PublishView.vue'),meta:{title:'Редактирование',private:true}},
    {path:'/:pathMatch(.*)*',component:()=>import('./views/NotFoundView.vue'),meta:{title:'Страница не найдена'}},
  ],
})
const sessionReady=restoreSession()
router.beforeEach(async to=>{await sessionReady;if(to.meta.private&&!auth.user)return {name:'auth',query:{next:to.fullPath}};if(to.name==='auth'&&auth.user)return {name:'profile'}})
router.afterEach(to=>{document.title=String(to.meta.title||'InstaMaps')+' · InstaMaps'})
if(nativeApp)document.documentElement.dataset.nativeApp="true"
installPhotoGlass()
createApp(App).use(router).mount('#app')

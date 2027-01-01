<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref,watch,nextTick} from 'vue'
import {useRouter} from 'vue-router'
import {auth,errorText,request,type Post} from '../api'
import {normalizeCount} from '../api'
const props=defineProps<{post:Post;compact?:boolean}>()
const emit=defineEmits<{updated:[post:Post]}>()
const router=useRouter()
const emojis=[['👍','Нравится'],['❤️','Люблю'],['😂','Смешно'],['😮','Удивительно'],['😢','Грустно'],['🔥','Огонь']] as const
const root=ref<HTMLElement>(),trigger=ref<HTMLButtonElement>(),open=ref(false),busy=ref(false),error=ref(''),choices=ref<HTMLElement>(),placement=ref({left:'0px',top:'0px'})
const reactionCount=computed(()=>props.post.reactions?.reduce((a,r)=>a+Math.max(0,r.count),0)||0)
const visible=computed(()=>emojis.filter(([emoji])=>props.post.reactions?.some(r=>r.emoji===emoji&&r.count>0)))
function close(returnFocus=false){open.value=false;if(returnFocus)nextTick(()=>trigger.value?.focus())}
function position(){if(!open.value||!trigger.value||!choices.value)return;const a=trigger.value.getBoundingClientRect(),b=choices.value.getBoundingClientRect(),margin=8;placement.value={left:Math.max(margin,Math.min(innerWidth-b.width-margin,a.right-b.width))+'px',top:Math.max(margin,Math.min(innerHeight-b.height-margin,a.top-b.height-8>=margin?a.top-b.height-8:a.bottom+8))+'px'}}
function toggle(){if(!auth.user){void router.push({name:'auth',query:{next:router.currentRoute.value.fullPath}});return};open.value=!open.value;if(open.value){error.value='';nextTick(()=>{position();choices.value?.querySelector<HTMLButtonElement>('button')?.focus({preventScroll:true})})}}
function outside(event:PointerEvent){if(open.value&&!root.value?.contains(event.target as Node)&&!choices.value?.contains(event.target as Node))close()}
function key(event:KeyboardEvent){
 if(!open.value)return
 if(event.key==='Escape'){event.preventDefault();event.stopPropagation();close(true);return}
 if(!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Home','End'].includes(event.key))return
 const items=[...choices.value?.querySelectorAll<HTMLButtonElement>('button')||[]];if(!items.length)return
 const i=items.indexOf(document.activeElement as HTMLButtonElement),step=event.key==='ArrowRight'||event.key==='ArrowDown'?1:-1
 event.preventDefault();items[event.key==='Home'?0:event.key==='End'?items.length-1:(i+step+items.length)%items.length]?.focus()
}
function blur(event:FocusEvent){if(open.value&&event.relatedTarget instanceof Node&&!root.value?.contains(event.relatedTarget)&&!choices.value?.contains(event.relatedTarget))close()}

async function react(emoji:string){
 if(busy.value||!auth.user||props.post.status!=='published')return
 busy.value=true;error.value='';const id=props.post.id,remove=props.post.my_reaction===emoji
 try{const updated=await request<{reactions:{emoji:string;count:number}[];my_reaction:string|null}>('/api/v1/posts/'+id+'/reaction',remove?{method:'DELETE'}:{method:'PUT',body:JSON.stringify({emoji})})
  if(props.post.id===id){emit('updated',{...props.post,...updated});close(true)}
 }catch(e){if(props.post.id===id){error.value=errorText(e);nextTick(position)}}finally{busy.value=false}
}
watch(()=>props.post.id,()=>{close();error.value=''})
onMounted(()=>{document.addEventListener('pointerdown',outside);window.addEventListener('resize',position);document.addEventListener('scroll',position,true)})
onBeforeUnmount(()=>{document.removeEventListener('pointerdown',outside);window.removeEventListener('resize',position);document.removeEventListener('scroll',position,true)})
</script>
<template>
 <div v-if="post.status==='published'" ref="root" class="post-reactions" :class="{compact}" @keydown="key" @focusout="blur">
  <button ref="trigger" class="reaction-trigger text-btn" type="button" :class="{reacted:!!post.my_reaction}" :aria-label="post.my_reaction?'Изменить реакцию: '+post.my_reaction:'Добавить реакцию'" :aria-expanded="open" :disabled="busy" @click="toggle">
   <span v-if="post.my_reaction" aria-hidden="true">{{post.my_reaction}}</span><svg v-else aria-hidden="true" width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M8 14c2 3 6 3 8 0M9 9h.01M15 9h.01"/></svg>
   <span>{{normalizeCount(reactionCount)}}</span>
  </button>
  <span v-if="visible.length&&!compact" class="reaction-summary" :aria-label="'Реакции: '+visible.map(([e,label])=>label+' '+post.reactions?.find(x=>x.emoji===e)?.count).join(', ')"><span v-for="[emoji,label] in visible.slice(0,3)" :key="emoji" :title="label">{{emoji}}</span></span>
  <Teleport to="body"><div v-if="open" ref="choices" :style="placement" class="reaction-choices" role="group" aria-label="Выберите реакцию" @keydown="key" @focusout="blur"><button v-for="[emoji,label] in emojis" :key="emoji" type="button" :title="label" :aria-label="label" :aria-pressed="post.my_reaction===emoji" :disabled="busy" @click="react(emoji)">{{emoji}}</button><p v-if="error" class="reaction-error" role="alert">{{error}}</p></div></Teleport>
 </div>
</template>
<style scoped>
.post-reactions{position:relative;display:inline-flex;align-items:center;gap:4px;min-width:0;color:inherit;flex:none}
.reaction-trigger{white-space:nowrap;min-height:40px;min-width:36px;font-size:14px;padding:4px 6px;display:inline-flex;align-items:center;gap:4px}
.reaction-trigger.reacted{color:var(--accent);font-weight:700}
.reaction-summary{display:flex;align-items:center;gap:0;line-height:1;font-size:12px}.reaction-summary>span{display:block}
.reaction-choices{position:fixed;z-index:2000;display:grid;grid-template-columns:repeat(6,1fr);gap:3px;padding:6px;border:1px solid var(--line);border-radius:999px;background:var(--surface);box-shadow:0 12px 32px #0005;min-width:max-content}
.reaction-choices button{display:grid;place-items:center;width:39px;height:39px;min-height:39px;border-radius:50%;border:1px solid transparent;background:transparent;font-size:21px;padding:0;color:var(--ink)}
.reaction-choices button:hover,.reaction-choices button[aria-pressed=true]{background:var(--accent-soft);border-color:var(--accent)}.reaction-choices button:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
.reaction-error{grid-column:1/-1;max-width:220px;padding:4px 7px;color:var(--danger,#d87b83);font-size:12px;white-space:normal;overflow-wrap:anywhere}
.compact .reaction-trigger{min-width:34px;min-height:36px;padding:3px 4px;font-size:12px}
@media(max-width:680px){.reaction-choices{grid-template-columns:repeat(3,1fr);border-radius:16px;min-width:0}.reaction-choices button{height:44px;width:44px;min-height:44px}.reaction-trigger{min-height:44px}}
</style>

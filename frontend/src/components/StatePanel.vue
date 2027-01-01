<script setup lang="ts">
import {computed} from 'vue'
import Icon from './Icon.vue'
type Kind='feed'|'search'|'map'|'profile'|'album'|'messages'|'notifications'|'saved'|'generic'
const props=withDefaults(defineProps<{loading?:boolean;error?:string;empty?:boolean;title?:string;description?:string;kind?:Kind;compact?:boolean}>(),{kind:'generic'})
const emit=defineEmits<{retry:[]}>()
const icons:Record<Kind,string>={feed:'camera',search:'search',map:'location',profile:'user',album:'grid',messages:'comment',notifications:'bell',saved:'image',generic:'image'}
const icon=computed(()=>props.error?'alert':icons[props.kind])
</script>
<template>
 <section v-if="loading||error||empty" class="state-panel state-panel-refined" :class="{'state-compact':compact,'state-loading':loading,'state-error':!loading&&!!error,'state-empty':!loading&&!error}" :data-state="loading?'loading':error?'error':'empty'" :role="loading?'status':error?'alert':undefined">
  <template v-if="loading">
   <div class="state-loading-indicator" aria-hidden="true"><span class="spinner"/></div>
   <div class="state-copy"><strong>Загрузка…</strong><p>Получаем данные.</p></div>
  </template>
  <template v-else>
   <div class="state-art" aria-hidden="true">
    <span class="state-art-orbit orbit-outer"/><span class="state-art-orbit orbit-inner"/>
    <span v-if="!error" class="state-art-accent accent-first"/><span v-if="!error" class="state-art-accent accent-second"/>
    <span class="state-art-glyph"><Icon :name="icon" :size="30"/></span>
   </div>
   <div class="state-copy"><strong>{{error?'Не удалось загрузить':title||'Здесь пока пусто'}}</strong><p v-if="error||description!==''">{{error||description||'Новые публикации появятся здесь.'}}</p></div>
   <div v-if="error||$slots.default" class="state-actions"><button v-if="error" class="button secondary" type="button" @click="emit('retry')">Повторить</button><slot v-else/></div>
  </template>
 </section>
</template>
<style scoped>
.state-panel-refined{position:relative;isolation:isolate;overflow:hidden;padding:clamp(20px,4vw,36px) 18px;gap:14px;min-height:230px;border:1px solid var(--line);border-radius:20px;background:radial-gradient(ellipse at 50% 0%,color-mix(in srgb,var(--accent,#aa83ef) 10%,transparent),transparent 64%),var(--surface);box-shadow:inset 0 1px 0 #ffffff0b}
.state-copy{display:grid;gap:6px;max-width:36ch;min-width:0}
.state-copy strong{font-size:clamp(17px,2.4vw,20px);color:var(--ink);font-weight:700;letter-spacing:-.02em;overflow-wrap:anywhere}
.state-copy p{margin:0;color:var(--muted);font-size:13px;line-height:1.55;overflow-wrap:anywhere}
.state-art{width:96px;height:80px;position:relative;display:grid;place-items:center;flex:none}
.state-art-orbit{position:absolute;inset:4px 12px;border:1px solid color-mix(in srgb,var(--accent) 23%,var(--line));border-radius:50%;transform:rotate(-25deg)}
.state-art-orbit.orbit-inner{inset:10px 4px;transform:rotate(28deg);opacity:.45}
.state-art-glyph{display:grid;place-items:center;position:relative;width:57px;height:57px;border-radius:19px;color:var(--accent);border:1px solid color-mix(in srgb,var(--accent) 25%,var(--line));background:color-mix(in srgb,var(--surface) 84%,var(--accent));box-shadow:0 12px 30px color-mix(in srgb,var(--accent) 15%,transparent),inset 0 1px 0 #ffffff13}
.state-art-accent{position:absolute;width:6px;height:6px;border-radius:50%;background:var(--accent);opacity:.7}.state-art-accent.accent-first{top:13px;right:13px}.state-art-accent.accent-second{bottom:11px;left:11px;width:4px;height:4px;opacity:.5}
.state-error .state-art-glyph{color:var(--danger,#d87b83);background:var(--surface);box-shadow:none}.state-error .state-art-orbit{opacity:.3}.state-error{background:var(--surface)}
.state-actions{display:flex;align-items:center;justify-content:center;flex-wrap:wrap;gap:8px;max-width:100%}.state-actions :deep(.button){max-width:100%;min-height:40px;white-space:normal;text-align:center}
.state-loading-indicator{width:44px;height:44px;display:grid;place-items:center;flex:none}
.state-loading{background:var(--surface);min-height:180px}.state-loading .state-copy strong{font-size:16px}
.state-panel-refined.state-compact{min-height:0;padding:16px 10px;gap:9px;border-radius:15px;margin-bottom:12px}
.state-compact .state-art{width:72px;height:59px}.state-compact .state-art-glyph{width:43px;height:43px;border-radius:14px}.state-compact .state-art-glyph :deep(svg){width:23px;height:23px}.state-compact .state-copy strong{font-size:15px}.state-compact .state-copy p{font-size:12px;line-height:1.4}.state-compact .state-actions :deep(.button){min-height:38px;font-size:12px}
@media(max-width:680px){.state-panel-refined{min-height:210px;padding:24px 12px}.state-panel-refined.state-compact{min-height:0;padding:14px 10px}.state-art{height:72px}}
@media(prefers-reduced-motion:reduce){.spinner{animation:none}}
</style>

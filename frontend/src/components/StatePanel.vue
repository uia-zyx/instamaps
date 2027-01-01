<script setup lang="ts">
import Icon from './Icon.vue'
defineProps<{loading?:boolean;error?:string;empty?:boolean;title?:string;description?:string}>()
defineEmits<{retry:[]}>()
</script>
<template><div v-if="loading" class="state-panel" role="status"><span class="spinner"></span><strong>Загрузка…</strong></div><div v-else-if="error" class="state-panel" role="alert"><span class="state-icon"><Icon name="alert" :size="32"/></span><strong>Не удалось загрузить</strong><p>{{error}}</p><button class="button secondary" @click="$emit('retry')">Повторить</button></div><div v-else-if="empty" class="state-panel"><span class="state-icon"><Icon name="image" :size="32"/></span><strong>{{title||'Здесь пока пусто'}}</strong><p>{{description||'Новые публикации появятся здесь.'}}</p><slot/></div></template>

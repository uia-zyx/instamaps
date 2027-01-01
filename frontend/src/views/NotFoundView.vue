<script setup lang="ts">
import Icon from '../components/Icon.vue'
</script>
<template><section class="page-section not-found"><div class="state-panel"><span class="state-icon"><Icon name="map" :size="38"/></span><p class="overline">404</p><h1>Похоже, мы<br>свернули не туда<span class="accent">.</span></h1><p>Страница не найдена или была перемещена.</p><RouterLink to="/feed" class="button primary"><Icon name="back" :size="18"/>Вернуться в ленту</RouterLink></div></section></template>

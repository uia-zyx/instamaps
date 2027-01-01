<script setup lang="ts">
defineProps<{name:string;size?:number}>()
const paths:Record<string,string>={
  home:'M3 10.5 12 3l9 7.5V21h-6v-7H9v7H3z',
  search:'M11 19a8 8 0 1 1 0-16 8 8 0 0 1 0 16zm6-2 4 4',
  map:'M3 6l6-3 6 3 6-3v15l-6 3-6-3-6 3zM9 3v15M15 6v15',
  plus:'M12 5v14M5 12h14',
  user:'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zm-8 9v-2a7 7 0 0 1 7-7h2a7 7 0 0 1 7 7v2',
  location:'M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 1 1 16 0zM12 13a3 3 0 1 0 0-6 3 3 0 0 0 0 6z',
  heart:'M20.8 8.6c0 4.1-4.8 8.4-8.8 11.4-4-3-8.8-7.3-8.8-11.4a4.8 4.8 0 0 1 8.8-2.7 4.8 4.8 0 0 1 8.8 2.7z',
  comment:'M20 11a8 8 0 0 1-8 8 9 9 0 0 1-4-1l-5 2 2-5a8 8 0 1 1 15-4z',
  eye:'M2 12s4-7 10-7 10 7 10 7-4 7-10 7-10-7-10-7zm10 3a3 3 0 1 0 0-6 3 3 0 0 0 0 6z',
  image:'M3 3h18v18H3zM3 16l5-5 4 4 3-3 6 6M16 8h.01',
  upload:'M12 16V4M7 9l5-5 5 5M4 16v5h16v-5',
  arrow:'M4 12h16M14 6l6 6-6 6',
  back:'M20 12H4m6-6-6 6 6 6',
  chevron:'M9 5l7 7-7 7',
  check:'m4 12 5 5 11-11',
  moon:'M20 15a9 9 0 0 1-11-11A9 9 0 1 0 20 15z',
  sun:'M12 5V2m0 20v-3M5 12H2m20 0h-3M7 7 4 4m16 16-3-3M17 7l3-3M4 20l3-3m5 10a5 5 0 1 0 0-10 5 5 0 0 0 0 10z',
  logout:'M10 17l5-5-5-5m5 5H3M13 3h8v18h-8',
  close:'m6 6 12 12M18 6 6 18',
  edit:'M4 20h4L20 8l-4-4L4 16zM13 7l4 4',
  trash:'M3 6h18M9 6V3h6v3m4 0-1 15H6L5 6M10 10v7m4-7v7',
  globe:'M12 22A10 10 0 1 0 12 2a10 10 0 0 0 0 20zM2 12h20M12 2c5 5 5 15 0 20-5-5-5-15 0-20z',
  grid:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  link:'M10 13l4-4m-6 6-2 2a4 4 0 0 1-6-6l4-4a4 4 0 0 1 6 0m4 2 2-2a4 4 0 0 1 6 6l-4 4a4 4 0 0 1-6 0',
  alert:'M12 3 2 21h20L12 3zM12 9v5m0 3h.01',
  camera:'M3 7h4l2-3h6l2 3h4v13H3zM12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8z',
  sliders:'M3 7h18M3 17h18M8 4v6m8 4v6',
  zoom:'M12 8v8M8 12h8',
}
</script>
<template><svg xmlns="http://www.w3.org/2000/svg" :width="size||22" :height="size||22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path :d="paths[name]||paths.alert"/></svg></template>

// Original synthetic longitude/latitude test texture, not a photograph.
import {createApp,h,ref} from 'vue'
import PanoramaViewer from '../src/components/PanoramaViewer.vue'
async function synthetic(width:number,height:number){
  const c=document.createElement('canvas');c.width=width;c.height=height
  const ctx=c.getContext('2d')!,im=ctx.createImageData(width,height)
  for(let y=0;y<height;y++)for(let x=0;x<width;x++){
    const i=(y*width+x)*4
    im.data[i]=Math.round(255*x/(width-1));im.data[i+1]=Math.round(255*(1-y/(height-1)))
    im.data[i+2]=((Math.floor(x/32)+Math.floor(y/32))%2)*160+40;im.data[i+3]=255
  }
  ctx.putImageData(im,0,0)
  return URL.createObjectURL(await new Promise<Blob>((resolve,reject)=>c.toBlob(b=>b?resolve(b):reject(new Error('fixture canvas')),'image/png')))
}
const proper=await synthetic(1024,512),flat=await synthetic(512,512)
const src=ref(proper)
createApp({setup:()=>()=>h('div',[
  h('p','Synthetic equirectangular grid: red = longitude, green = latitude.'),
  h('button',{onClick:()=>src.value=proper},'Valid panorama'),
  h('button',{onClick:()=>src.value=flat},'Invalid panorama'),
  h('button',{onClick:()=>src.value='https://invalid.example.invalid/not-a-media.jpg'},'Unsafe URL'),
  h('div',{id:'fixture'},[h(PanoramaViewer,{src:src.value,alt:'Synthetic panorama'})])
])}).mount('#app')

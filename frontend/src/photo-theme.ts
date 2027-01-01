/**
 * Vue integration for the same framework-independent Liquid Glass modules
 * vendored in RustMap Studio. React components and WebGL engine are not mounted.
 */
import {glassTokens,type GlassThemeName} from './vendor/liquid-glass/tokens'
import {createRefractionMap} from './vendor/liquid-glass/refractionMap'
import {stepSpring,PRESS,type Spring} from './vendor/liquid-glass/physics'

let installed=false
export function installPhotoGlass(){
 if(installed||typeof document==='undefined')return
 installed=true
 const root=document.documentElement
 const sync=()=>{
  const name:GlassThemeName=root.dataset.theme==='light'?'light':'dark'
  for(const [key,value] of Object.entries(glassTokens[name]))root.style.setProperty('--liquid-'+key.replace(/[A-Z]/g,m=>'-'+m.toLowerCase()),value)
 }
 sync();new MutationObserver(sync).observe(root,{attributes:true,attributeFilter:['data-theme']})
 const media=matchMedia('(hover: hover) and (pointer: fine) and (prefers-reduced-motion: no-preference)')
 if(media.matches&&typeof CSS!=='undefined'&&CSS.supports('backdrop-filter','url(#photo-glass-refraction) blur(8px)')){
  const build=()=>{
   if(!media.matches)return
   // Bounded 176×40 map; no video snapshot, no WebGPU and no per-frame texture generation.
   try{
    const map=createRefractionMap('rounded',176,40,20,.025,{width:176,height:40})
    if(!map)return
    const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg')
    svg.setAttribute('width','0');svg.setAttribute('height','0');svg.setAttribute('aria-hidden','true');svg.classList.add('photo-glass-defs')
    const defs=document.createElementNS(ns,'defs'),filter=document.createElementNS(ns,'filter')
    filter.setAttribute('id','photo-glass-refraction');filter.setAttribute('x','0');filter.setAttribute('y','0');filter.setAttribute('width','1');filter.setAttribute('height','1');filter.setAttribute('filterUnits','objectBoundingBox');filter.setAttribute('primitiveUnits','objectBoundingBox');filter.setAttribute('color-interpolation-filters','sRGB')
    const img=document.createElementNS(ns,'feImage');img.setAttribute('href',map.href);img.setAttribute('x','0');img.setAttribute('y','0');img.setAttribute('width','1');img.setAttribute('height','1');img.setAttribute('preserveAspectRatio','none');img.setAttribute('result','photoEdge')
    const displacement=document.createElementNS(ns,'feDisplacementMap');displacement.setAttribute('in','SourceGraphic');displacement.setAttribute('in2','photoEdge');displacement.setAttribute('scale',String(Math.min(.024,map.scale/176)));displacement.setAttribute('xChannelSelector','R');displacement.setAttribute('yChannelSelector','G')
    filter.append(img,displacement);defs.append(filter);svg.append(defs);document.body.append(svg)
    root.dataset.photoRefraction='on'
   }catch{/* CSS frosting remains available on all browsers. */}
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',build,{once:true});else build()
 }
 // Upstream analytical spring for bounded pointer press feedback. No RAF when idle.
 let element:HTMLElement|null=null,frame=0,last=0,target=0
 const spring:Spring={x:0,v:0}
 function animate(now:number){
  const dt=last?Math.min(.035,(now-last)/1000):1/60;last=now
  const moving=stepSpring(spring,target,PRESS.omega,PRESS.zeta,dt)
  if(element)element.style.setProperty('--liquid-press-scale',String(1-.038*spring.x))
  if(moving){frame=requestAnimationFrame(animate)}else{frame=0;last=0;if(!target){element?.style.removeProperty('--liquid-press-scale');element=null}}
 }
 function start(){if(!frame)frame=requestAnimationFrame(animate)}
 document.addEventListener('pointerdown',event=>{
  if(!media.matches||event.button!==0||!(event.target instanceof Element))return
  const next=event.target.closest<HTMLElement>('.glass-pill,.nav-item,.button.primary,.photo-actions button')
  if(!next||next.matches(':disabled,[aria-disabled=true]'))return
  if(element!==next){element?.style.removeProperty('--liquid-press-scale');spring.x=0;spring.v=0}
  element=next;target=1;start()
 },{passive:true})
 const release=()=>{if(element){target=0;start()}}
 window.addEventListener('pointerup',release,{passive:true});window.addEventListener('pointercancel',release,{passive:true});window.addEventListener('blur',release)
 media.addEventListener('change',()=>{if(!media.matches){delete root.dataset.photoRefraction;if(frame)cancelAnimationFrame(frame);frame=0;last=0;target=0;element?.style.removeProperty('--liquid-press-scale');element=null}})
}

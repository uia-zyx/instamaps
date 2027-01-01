import {request,type Post} from './api'
export type Album={id:number;owner_id:number;title:string;description:string;visibility:'public'|'private';created_at:string;updated_at:string;posts_count:number}
export type AlbumInput={title:string;description?:string;visibility:'public'|'private'}
const payload=(method:string,body:unknown)=>({method,body:JSON.stringify(body)})
const params=(before?:number)=>'?limit=20'+(before?'&before='+before:'')
export const listAlbums=(user:number,before?:number,signal?:AbortSignal)=>request<{albums:Album[];has_more:boolean;next_cursor:number|null}>('/api/v1/users/'+user+'/albums'+params(before),{signal})
export const getAlbum=(id:number,before?:number,signal?:AbortSignal)=>request<{album:Album;posts:Post[];has_more:boolean;next_cursor:number|null}>('/api/v1/albums/'+id+params(before),{signal})
export const saveAlbum=(body:AlbumInput,id?:number)=>request<Album>('/api/v1/albums'+(id?'/'+id:''),payload(id?'PATCH':'POST',body))
export const deleteAlbum=(id:number)=>request<void>('/api/v1/albums/'+id,{method:'DELETE'})
export const setAlbumPost=(album:number,post:number,added:boolean)=>request<{album_id:number;post_id:number;added:boolean}>('/api/v1/albums/'+album+'/posts/'+post,{method:added?'PUT':'DELETE'})

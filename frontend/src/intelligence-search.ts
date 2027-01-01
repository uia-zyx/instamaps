import {readonly,ref} from 'vue'
import {request,type Post,type User} from './api'
export type SearchType='posts'|'users'|'albums'
export type SearchMedia='image'|'video'
export type SearchSort='relevance'|'recent'
export type SearchAlbum={id:number;owner_id:number;title:string;description:string|null;visibility:'public';created_at:string;updated_at:string;posts_count:number}
export type SearchInput={q:string;type:SearchType;media?:SearchMedia;sort?:SearchSort;limit?:number;offset?:number;tags?:string[];bbox?:[number,number,number,number];from?:string;to?:string;category?:string}
export type SearchResponse=
 {type:'posts';results:Post[];total_count:number;has_more:boolean}|
 {type:'users';results:User[];total_count:number;has_more:boolean}|
 {type:'albums';results:SearchAlbum[];total_count:number;has_more:boolean}
export function smartSearch(input:SearchInput,signal?:AbortSignal){return request<SearchResponse>('/api/v1/search',{method:'POST',body:JSON.stringify(input),signal})}
// Ephemeral handoff from the global search box. Consumed on navigation, never persisted.
const pending=ref<{query:string}|null>(null)
export const smartSearchHandoff=readonly(pending)
export function handoffSmartSearch(query:string){pending.value={query:query.slice(0,120)}}
export function takeSmartSearch(){const item=pending.value;pending.value=null;return item?.query}

import {request,type PostPage,type Comment} from './api'
export type SocialStats={followers_count:number;following_count:number;following_by_me:boolean}
export function socialStats(id:number,signal?:AbortSignal){return request<SocialStats>('/api/v1/users/'+id+'/social',{signal})}
export function setFollowing(id:number,following:boolean){return request<SocialStats>('/api/v1/users/'+id+'/follow',{method:following?'POST':'DELETE'})}
export function setBookmark(id:number,bookmarked:boolean){return request<{bookmarked_by_me:boolean}>('/api/v1/posts/'+id+'/bookmark',{method:bookmarked?'POST':'DELETE'})}
export function listBookmarks(offset=0,limit=20,signal?:AbortSignal){return request<PostPage>('/api/v1/users/me/bookmarks?offset='+offset+'&limit='+limit,{signal})}
export function editComment(postId:number,commentId:string|number,text:string){return request<Comment>('/api/v1/posts/'+postId+'/comments/'+encodeURIComponent(String(commentId)),{method:'PATCH',body:JSON.stringify({text})})}
export function deleteComment(postId:number,commentId:string|number){return request<void>('/api/v1/posts/'+postId+'/comments/'+encodeURIComponent(String(commentId)),{method:'DELETE'})}

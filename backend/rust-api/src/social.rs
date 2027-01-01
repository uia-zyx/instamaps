//! Public social graph and private bookmarks. All reads and writes are parameterized;
//! mutations use transactional row locks to preserve visibility and ownership.
use crate::{auth, ApiError, AppState, Result};
use axum::{extract::{Path, Query, State}, http::{HeaderMap, StatusCode}, Json};
use serde::Deserialize;
use serde_json::{json, Value};
use sqlx::{Postgres, Row, Transaction};

#[derive(Default, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub(crate) struct CursorPage { after: Option<i64>, limit: Option<i64> }
#[derive(Default, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub(crate) struct BookmarkPage { offset: Option<i64>, limit: Option<i64> }
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct EditComment { text: String }

fn positive(id: i64) -> Result<i64> {
    if id > 0 { Ok(id) } else { Err(ApiError::bad("Invalid identifier")) }
}
fn page_limit(limit: Option<i64>) -> Result<i64> {
    let n=limit.unwrap_or(20);
    if (1..=100).contains(&n) { Ok(n) } else { Err(ApiError::bad("Invalid pagination: limit 1–100")) }
}
fn cursor_page(p: CursorPage) -> Result<(i64,i64)> {
    let after=p.after.unwrap_or(0);
    if after<0 { return Err(ApiError::bad("Invalid cursor")); }
    Ok((after, page_limit(p.limit)?))
}
fn bookmark_page(p: BookmarkPage) -> Result<(i64,i64)> {
    let offset=p.offset.unwrap_or(0);
    if !(0..=100_000).contains(&offset) {return Err(ApiError::bad("Invalid pagination: offset 0–100000"));}
    Ok((offset,page_limit(p.limit)?))
}
fn comment_text(raw: &str) -> Result<String> {
    let text=raw.trim();
    if text.is_empty() || text.chars().count()>2000 || text.chars().any(|c|c.is_control() && !matches!(c,'\n'|'\r'|'\t')) {
        return Err(ApiError::bad("Invalid comment text: expected 1–2000 characters"));
    }
    Ok(text.to_owned())
}

/// The target must still be active. A deactivated user's profile and graph are not public.
async fn graph_counts(tx: &mut Transaction<'_,Postgres>,target:i64,viewer:i64)->Result<Value>{
    let value=sqlx::query_scalar::<_,sqlx::types::Json<Value>>(
        "SELECT jsonb_build_object(
           'followers_count',(SELECT count(*) FROM instamaps_v3.follows f JOIN instamaps_v3.users other ON other.id=f.follower_id AND other.is_active WHERE f.following_id=u.id),
           'following_count',(SELECT count(*) FROM instamaps_v3.follows f JOIN instamaps_v3.users other ON other.id=f.following_id AND other.is_active WHERE f.follower_id=u.id),
           'following_by_me',EXISTS(SELECT 1 FROM instamaps_v3.follows f WHERE f.follower_id=$2 AND f.following_id=u.id))
         FROM instamaps_v3.users u WHERE u.id=$1 AND u.is_active")
        .bind(target).bind(viewer).fetch_optional(&mut **tx).await?.ok_or_else(ApiError::missing)?;
    Ok(value.0)
}

pub(crate) async fn profile_social(State(s):State<AppState>,headers:HeaderMap,Path(id):Path<i64>)->Result<Json<Value>>{
    let target=positive(id)?;
    let viewer=auth::viewer(&s,&headers).await?.unwrap_or(0);
    let mut tx=s.db.begin().await?;
    let value=graph_counts(&mut tx,target,viewer).await?;
    tx.commit().await?;
    Ok(Json(value))
}

async fn mutate_follow(s:&AppState,headers:&HeaderMap,target:i64,wanted:bool)->Result<Json<Value>>{
    let viewer=auth::require_user(s,headers).await?;
    let target=positive(target)?;
    if viewer==target {return Err(ApiError::bad("Cannot follow your own profile"));}
    let mut tx=s.db.begin().await?;
    // Key-order locking avoids opposite-direction user-lock races; SHARE also excludes
    // changes to is_active while the relation is written. One unique row is authoritative.
    let active=sqlx::query_scalar::<_,i64>("SELECT id FROM instamaps_v3.users WHERE id IN ($1,$2) AND is_active ORDER BY id FOR SHARE")
        .bind(viewer).bind(target).fetch_all(&mut *tx).await?;
    if !active.contains(&viewer){return Err(ApiError::unauthorized());}
    if !active.contains(&target){return Err(ApiError::missing());}
    if wanted {
        sqlx::query("INSERT INTO instamaps_v3.follows(follower_id,following_id) VALUES($1,$2) ON CONFLICT DO NOTHING")
            .bind(viewer).bind(target).execute(&mut *tx).await?;
    } else {
        sqlx::query("DELETE FROM instamaps_v3.follows WHERE follower_id=$1 AND following_id=$2")
            .bind(viewer).bind(target).execute(&mut *tx).await?;
    }
    let value=graph_counts(&mut tx,target,viewer).await?;
    tx.commit().await?;
    Ok(Json(value))
}

pub(crate) async fn follow_user(State(s):State<AppState>,headers:HeaderMap,Path(id):Path<i64>)->Result<Json<Value>>{mutate_follow(&s,&headers,id,true).await}
pub(crate) async fn unfollow_user(State(s):State<AppState>,headers:HeaderMap,Path(id):Path<i64>)->Result<Json<Value>>{mutate_follow(&s,&headers,id,false).await}

async fn graph_list(s:&AppState,headers:&HeaderMap,target:i64,p:CursorPage,incoming:bool)->Result<Json<Value>>{
    let target=positive(target)?;
    let _viewer=auth::viewer(s,headers).await?;
    let (after,limit)=cursor_page(p)?;
    let mut tx=s.db.begin().await?;
    sqlx::query("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY").execute(&mut *tx).await?;
    let exists=sqlx::query_scalar::<_,bool>("SELECT EXISTS(SELECT 1 FROM instamaps_v3.users WHERE id=$1 AND is_active)")
        .bind(target).fetch_one(&mut *tx).await?;
    if !exists {return Err(ApiError::missing());}
    // Two static SQL variants; neither constructs SQL from client-provided strings.
    let statement=if incoming {
        "SELECT u.id,u.username,u.bio,u.avatar_url FROM instamaps_v3.follows f JOIN instamaps_v3.users u ON u.id=f.follower_id AND u.is_active WHERE f.following_id=$1 AND f.follower_id>$2 ORDER BY f.follower_id LIMIT $3"
    } else {
        "SELECT u.id,u.username,u.bio,u.avatar_url FROM instamaps_v3.follows f JOIN instamaps_v3.users u ON u.id=f.following_id AND u.is_active WHERE f.follower_id=$1 AND f.following_id>$2 ORDER BY f.following_id LIMIT $3"
    };
    let rows=sqlx::query(statement).bind(target).bind(after).bind(limit+1).fetch_all(&mut *tx).await?;
    let has_more=rows.len()>limit as usize;
    let mut users=Vec::new();
    let mut last_id=None;
    for row in rows.iter().take(limit as usize) {
        let id:i64=row.try_get("id")?;
        last_id=Some(id);
        users.push(json!({"id":id,"username":row.try_get::<String,_>("username")?,"bio":row.try_get::<String,_>("bio")?,"avatar_url":row.try_get::<Option<String>,_>("avatar_url")?}));
    }
    tx.commit().await?;
    Ok(Json(json!({"users":users,"has_more":has_more,"next_cursor":if has_more {last_id} else {None}})))
}
pub(crate) async fn followers(State(s):State<AppState>,headers:HeaderMap,Path(id):Path<i64>,Query(p):Query<CursorPage>)->Result<Json<Value>>{graph_list(&s,&headers,id,p,true).await}
pub(crate) async fn following(State(s):State<AppState>,headers:HeaderMap,Path(id):Path<i64>,Query(p):Query<CursorPage>)->Result<Json<Value>>{graph_list(&s,&headers,id,p,false).await}

/// A bookmark may only point at a currently public post, even when the caller owns the draft.
async fn lock_published(tx:&mut Transaction<'_,Postgres>,post:i64)->Result<()> {
    let found=sqlx::query_scalar::<_,i64>("SELECT p.id FROM instamaps_v3.posts p JOIN instamaps_v3.users u ON u.id=p.author_id AND u.is_active WHERE p.id=$1 AND p.status='published' FOR SHARE OF p,u")
        .bind(post).fetch_optional(&mut **tx).await?;
    if found.is_none(){return Err(ApiError::missing());}
    Ok(())
}

pub(crate) async fn bookmark_state(State(s):State<AppState>,headers:HeaderMap,Path(post):Path<i64>)->Result<Json<Value>>{
    let user=auth::require_user(&s,&headers).await?;
    let post=positive(post)?;
    let mut tx=s.db.begin().await?;
    lock_published(&mut tx,post).await?;
    let state=sqlx::query_scalar::<_,bool>("SELECT EXISTS(SELECT 1 FROM instamaps_v3.bookmarks WHERE user_id=$1 AND post_id=$2)")
        .bind(user).bind(post).fetch_one(&mut *tx).await?;
    tx.commit().await?;
    Ok(Json(json!({"bookmarked_by_me":state})))
}

pub(crate) async fn bookmark_post(State(s):State<AppState>,headers:HeaderMap,Path(post):Path<i64>)->Result<Json<Value>>{
    let user=auth::require_user(&s,&headers).await?;
    let post=positive(post)?;
    let mut tx=s.db.begin().await?;
    lock_published(&mut tx,post).await?;
    sqlx::query("INSERT INTO instamaps_v3.bookmarks(user_id,post_id) VALUES($1,$2) ON CONFLICT DO NOTHING")
        .bind(user).bind(post).execute(&mut *tx).await?;
    tx.commit().await?;
    Ok(Json(json!({"bookmarked_by_me":true})))
}

pub(crate) async fn unbookmark_post(State(s):State<AppState>,headers:HeaderMap,Path(post):Path<i64>)->Result<Json<Value>>{
    let user=auth::require_user(&s,&headers).await?;
    let post=positive(post)?;
    // Idempotently remove even a now-hidden/deleted item's private bookmark. Do not query
    // or disclose post existence; the caller can only modify their own association.
    sqlx::query("DELETE FROM instamaps_v3.bookmarks WHERE user_id=$1 AND post_id=$2")
        .bind(user).bind(post).execute(&s.db).await?;
    Ok(Json(json!({"bookmarked_by_me":false})))
}

pub(crate) async fn bookmarks(State(s):State<AppState>,headers:HeaderMap,Query(p):Query<BookmarkPage>)->Result<Json<Value>>{
    let user=auth::require_user(&s,&headers).await?;
    let (offset,limit)=bookmark_page(p)?;
    let mut tx=s.db.begin().await?;
    sqlx::query("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY").execute(&mut *tx).await?;
    const FILTER:&str=" FROM instamaps_v3.bookmarks b JOIN instamaps_v3.posts p ON p.id=b.post_id AND p.status='published' JOIN instamaps_v3.users u ON u.id=p.author_id AND u.is_active WHERE b.user_id=$1";
    let count_sql=format!("SELECT count(*){FILTER}");
    let page_sql=format!("SELECT instamaps_v3.post_json(p.id,$1){FILTER} ORDER BY b.created_at DESC,b.post_id DESC LIMIT $2 OFFSET $3");
    let total=sqlx::query_scalar::<_,i64>(&count_sql).bind(user).fetch_one(&mut *tx).await?;
    let found=sqlx::query_scalar::<_,sqlx::types::Json<Value>>(&page_sql).bind(user).bind(limit).bind(offset).fetch_all(&mut *tx).await?;
    tx.commit().await?;
    Ok(Json(json!({"posts":found.into_iter().map(|r|r.0).collect::<Vec<_>>(),"total_count":total,"total_pages":(total+limit-1)/limit})))
}

async fn lock_comment(tx:&mut Transaction<'_,Postgres>,post:i64,comment:i64,viewer:i64)->Result<()> {
    // Same lock order as existing posts::comment: lock the visible post, then the comment.
    // A public comment on a since-unpublished post isn't accessible to a non-owner.
    let found=sqlx::query_scalar::<_,i64>("SELECT p.id FROM instamaps_v3.posts p JOIN instamaps_v3.users u ON u.id=p.author_id AND u.is_active WHERE p.id=$1 AND (p.status='published' OR p.author_id=$2) FOR SHARE OF p,u")
        .bind(post).bind(viewer).fetch_optional(&mut **tx).await?;
    if found.is_none(){return Err(ApiError::missing());}
    let author=sqlx::query_scalar::<_,i64>("SELECT user_id FROM instamaps_v3.comments WHERE id=$1 AND post_id=$2 FOR UPDATE")
        .bind(comment).bind(post).fetch_optional(&mut **tx).await?.ok_or_else(ApiError::missing)?;
    if author!=viewer {return Err(ApiError::forbidden());}
    Ok(())
}

pub(crate) async fn edit_comment(State(s):State<AppState>,headers:HeaderMap,Path((post,comment)):Path<(i64,i64)>,Json(body):Json<EditComment>)->Result<Json<Value>>{
    let viewer=auth::require_user(&s,&headers).await?;
    let post=positive(post)?;
    let comment=positive(comment)?;
    let text=comment_text(&body.text)?;
    let mut tx=s.db.begin().await?;
    lock_comment(&mut tx,post,comment,viewer).await?;
    let value=sqlx::query_scalar::<_,sqlx::types::Json<Value>>(
        "WITH c AS (UPDATE instamaps_v3.comments SET edited_at=CASE WHEN text IS DISTINCT FROM $4 THEN now() ELSE edited_at END,text=$4 WHERE id=$1 AND post_id=$2 AND user_id=$3 RETURNING *)
         SELECT jsonb_build_object('id',c.id::text,'userId',c.user_id::text,'user',u.username,'text',c.text,'createdAt',c.created_at,'editedAt',c.edited_at) FROM c JOIN instamaps_v3.users u ON u.id=c.user_id")
        .bind(comment).bind(post).bind(viewer).bind(text).fetch_one(&mut *tx).await?;
    tx.commit().await?;
    Ok(Json(value.0))
}

pub(crate) async fn delete_comment(State(s):State<AppState>,headers:HeaderMap,Path((post,comment)):Path<(i64,i64)>)->Result<StatusCode>{
    let viewer=auth::require_user(&s,&headers).await?;
    let post=positive(post)?;
    let comment=positive(comment)?;
    let mut tx=s.db.begin().await?;
    lock_comment(&mut tx,post,comment,viewer).await?;
    sqlx::query("DELETE FROM instamaps_v3.comments WHERE id=$1 AND post_id=$2 AND user_id=$3")
        .bind(comment).bind(post).bind(viewer).execute(&mut *tx).await?;
    tx.commit().await?;
    Ok(StatusCode::NO_CONTENT)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]fn pagination_is_bounded(){
        assert_eq!(cursor_page(CursorPage::default()).unwrap(),(0,20));
        assert_eq!(cursor_page(CursorPage{after:Some(i64::MAX),limit:Some(100)}).unwrap(),(i64::MAX,100));
        assert!(cursor_page(CursorPage{after:Some(-1),limit:None}).is_err());
        assert!(cursor_page(CursorPage{after:None,limit:Some(101)}).is_err());
        assert!(bookmark_page(BookmarkPage{offset:Some(100_001),limit:None}).is_err());
        assert!(positive(0).is_err());
    }
    #[test]fn comment_validation_is_consistent(){
        assert_eq!(comment_text("  Привет!\n ").unwrap(),"Привет!");
        assert!(comment_text(" ").is_err());
        assert!(comment_text("bad\0text").is_err());
        assert!(comment_text(&"я".repeat(2000)).is_ok());
        assert!(comment_text(&"я".repeat(2001)).is_err());
    }
}

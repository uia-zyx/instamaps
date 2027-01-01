//! Durable public-post emoji reactions. One choice per user/post; distinct from likes.
use crate::{auth,ApiError,AppState,Result};
use axum::{extract::{Path,State},http::HeaderMap,Json};
use serde::Deserialize;
use serde_json::Value;

const EMOJIS:[&str;6]=["👍","❤️","😂","😮","😢","🔥"];
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct PutReaction { emoji:String }

async fn mutate(s:&AppState,headers:&HeaderMap,id:i64,emoji:Option<&str>)->Result<Json<Value>>{
    let user=auth::require_user(s,headers).await?;
    if id<=0 {return Err(ApiError::missing());}
    if emoji.is_some_and(|e|!EMOJIS.contains(&e)){return Err(ApiError::bad("Unsupported reaction emoji"));}
    let mut tx=s.db.begin().await?;
    // Lock the live post and both active users until commit. A concurrent
    // unpublish/delete/deactivation cannot pass visibility and race the write.
    let found=sqlx::query_scalar::<_,i64>(
        "SELECT p.id FROM instamaps_v3.posts p
         JOIN instamaps_v3.users author ON author.id=p.author_id AND author.is_active
         JOIN instamaps_v3.users actor ON actor.id=$2 AND actor.is_active
         WHERE p.id=$1 AND p.status='published' FOR SHARE OF p,author,actor")
        .bind(id).bind(user).fetch_optional(&mut *tx).await?;
    if found.is_none(){return Err(ApiError::missing());}
    if let Some(emoji)=emoji{
        sqlx::query("INSERT INTO instamaps_v3.post_reactions(post_id,user_id,emoji) VALUES($1,$2,$3)
                     ON CONFLICT(post_id,user_id) DO UPDATE SET emoji=EXCLUDED.emoji
                     WHERE post_reactions.emoji IS DISTINCT FROM EXCLUDED.emoji")
            .bind(id).bind(user).bind(emoji).execute(&mut *tx).await?;
    }else{
        sqlx::query("DELETE FROM instamaps_v3.post_reactions WHERE post_id=$1 AND user_id=$2")
            .bind(id).bind(user).execute(&mut *tx).await?;
    }
    let summary=sqlx::query_scalar::<_,sqlx::types::Json<Value>>(
        "SELECT instamaps_v3.post_reaction_summary($1,$2)")
        .bind(id).bind(user).fetch_one(&mut *tx).await?.0;
    tx.commit().await?;
    Ok(Json(summary))
}

pub(crate) async fn put(State(s):State<AppState>,headers:HeaderMap,Path(id):Path<i64>,Json(body):Json<PutReaction>)->Result<Json<Value>>{
    mutate(&s,&headers,id,Some(&body.emoji)).await
}
pub(crate) async fn remove(State(s):State<AppState>,headers:HeaderMap,Path(id):Path<i64>)->Result<Json<Value>>{
    mutate(&s,&headers,id,None).await
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn bounded_canonical_emoji(){
        assert_eq!(EMOJIS.len(),6);
        for emoji in EMOJIS{assert!(EMOJIS.contains(&emoji));}
        for emoji in ["","❤","👍👍","👍🏻","🦦","❤️ "] {assert!(!EMOJIS.contains(&emoji));}
    }
}

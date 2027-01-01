//! Private durable social notifications. No direct-message data or public cache use.
use crate::{auth, ApiError, AppState, Result};
use axum::{extract::{Query, State},http::{header, HeaderMap},Json};
use serde::Deserialize;
use serde_json::{json, Value};
use sqlx::{Postgres,Transaction};

const MAX_SAFE_ID:i64=9_007_199_254_740_991;
type PrivateJson=([(header::HeaderName,&'static str);1],Json<Value>);
fn private_json(value:Value)->PrivateJson {
    ([(header::CACHE_CONTROL,"private, no-store")],Json(value))
}
#[derive(Default,Deserialize)]
#[serde(default,deny_unknown_fields)]
pub(crate) struct InboxPage { before:Option<i64>,limit:Option<i64> }
#[derive(Default,Deserialize)]
#[serde(default,deny_unknown_fields)]
pub(crate) struct MarkRead { through_id:Option<i64> }
fn valid_cursor(id:Option<i64>)->Result<Option<i64>> {
    if id.is_some_and(|id|!(1..=MAX_SAFE_ID).contains(&id)){
        return Err(ApiError::bad("Invalid notification cursor"));
    }
    Ok(id)
}
fn limit(value:Option<i64>)->Result<i64> {
    let n=value.unwrap_or(20);
    if !(1..=100).contains(&n){return Err(ApiError::bad("Invalid limit: 1–100"));}
    Ok(n)
}
async fn unread(tx:&mut Transaction<'_,Postgres>,viewer:i64)->Result<i64>{
    Ok(sqlx::query_scalar("SELECT count(*) FROM instamaps_v3.visible_social_notifications WHERE recipient_id=$1 AND read_at IS NULL")
        .bind(viewer).fetch_one(&mut **tx).await?)
}
pub(crate) async fn list(State(s):State<AppState>,headers:HeaderMap,Query(p):Query<InboxPage>)->Result<PrivateJson>{
    let viewer=auth::require_user(&s,&headers).await?;
    let before=valid_cursor(p.before)?;
    let limit=limit(p.limit)?;
    let mut tx=s.db.begin().await?;
    sqlx::query("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY").execute(&mut *tx).await?;
    let rows=sqlx::query_scalar::<_,sqlx::types::Json<Value>>(
        "SELECT jsonb_build_object('id',id,'kind',kind,'actor',jsonb_build_object('id',actor_id,'username',actor_username,'avatar_url',actor_avatar_url),'post_id',post_id,'comment_id',comment_id,'created_at',created_at,'read_at',read_at)
        FROM instamaps_v3.visible_social_notifications WHERE recipient_id=$1 AND ($2::bigint IS NULL OR id<$2)
        ORDER BY id DESC LIMIT $3")
        .bind(viewer).bind(before).bind(limit+1).fetch_all(&mut *tx).await?;
    let unread_count=unread(&mut tx,viewer).await?;
    tx.commit().await?;
    let has_more=rows.len()>limit as usize;
    Ok(private_json(json!({"notifications":rows.into_iter().take(limit as usize).map(|r|r.0).collect::<Vec<_>>(),
        "has_more":has_more,"unread_count":unread_count})))
}
pub(crate) async fn mark_read(State(s):State<AppState>,headers:HeaderMap,Json(b):Json<MarkRead>)->Result<PrivateJson>{
    let viewer=auth::require_user(&s,&headers).await?;
    let through=valid_cursor(b.through_id)?;
    let mut tx=s.db.begin().await?;
    let marked=sqlx::query("UPDATE instamaps_v3.social_notifications n SET read_at=clock_timestamp()
        WHERE n.recipient_id=$1 AND n.read_at IS NULL AND ($2::bigint IS NULL OR n.id<=$2)
        AND EXISTS(SELECT 1 FROM instamaps_v3.visible_social_notifications v WHERE v.recipient_id=$1 AND v.id=n.id)")
        .bind(viewer).bind(through).execute(&mut *tx).await?.rows_affected();
    let unread_count=unread(&mut tx,viewer).await?;
    tx.commit().await?;
    Ok(private_json(json!({"marked_count":marked,"unread_count":unread_count})))
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn bounded_cursor_and_limit(){
        assert_eq!(valid_cursor(None).unwrap(),None);
        assert_eq!(valid_cursor(Some(5)).unwrap(),Some(5));
        assert!(valid_cursor(Some(0)).is_err());
        assert!(valid_cursor(Some(MAX_SAFE_ID+1)).is_err());
        assert_eq!(limit(None).unwrap(),20);
        assert!(limit(Some(0)).is_err());
        assert!(limit(Some(101)).is_err());
        assert!(serde_json::from_str::<MarkRead>(r#"{"recipient_id":3}"#).is_err());
    }
}

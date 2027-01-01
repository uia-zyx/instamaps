use crate::{ApiError, AppState, Result};
use argon2::{
    password_hash::{PasswordHash, PasswordHasher, PasswordVerifier, SaltString}, Argon2,
};
use axum::{
    body::to_bytes,
    extract::{FromRequest, Multipart, Path, Request, State},
    http::{header, HeaderMap, StatusCode},
    Json,
};
use jsonwebtoken::{decode, encode, Algorithm, DecodingKey, EncodingKey, Header, Validation};
use rand_core::OsRng;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sqlx::Row;

#[derive(Debug, Deserialize, Serialize)]
struct Claims {
    sub: String,
    iss: String,
    aud: String,
    exp: i64,
    iat: i64,
}

pub(crate) fn hash_password(password: &str) -> std::result::Result<String, argon2::password_hash::Error> {
    Argon2::default().hash_password(password.as_bytes(), &SaltString::generate(&mut OsRng)).map(|hash| hash.to_string())
}

fn verify_password(password: &str, hash: &str) -> bool {
    if hash.starts_with("$2a$") || hash.starts_with("$2b$") || hash.starts_with("$2y$") {
        return bcrypt::verify(password, hash).unwrap_or(false);
    }
    PasswordHash::new(hash).ok().is_some_and(|parsed| Argon2::default().verify_password(password.as_bytes(), &parsed).is_ok())
}

fn token(s: &AppState, id: i64) -> Result<String> {
    let now = chrono::Utc::now().timestamp();
    let claims = Claims { sub: id.to_string(), iss: "instamaps".into(), aud: "instamaps-ui".into(), exp: now + 3600, iat: now };
    encode(&Header::new(Algorithm::HS256), &claims, &EncodingKey::from_secret(s.jwt_secret.as_slice())).map_err(|_| ApiError::internal())
}

fn decode_session(secret: &[u8], raw: &str) -> Result<(i64,i64)> {
    let mut validation = Validation::new(Algorithm::HS256);
    validation.set_issuer(&["instamaps"]);
    validation.set_audience(&["instamaps-ui"]);
    validation.set_required_spec_claims(&["exp", "sub", "iss", "aud"]);
    validation.leeway = 5;
    let claims = decode::<Claims>(raw, &DecodingKey::from_secret(secret), &validation)
        .map_err(|_| ApiError::unauthorized())?.claims;
    let id = claims.sub.parse::<i64>().map_err(|_| ApiError::unauthorized())?;
    if id<=0 { return Err(ApiError::unauthorized()); }
    Ok((id,claims.exp))
}

fn decode_id(secret:&[u8],raw:&str)->Result<i64>{
    let (id, exp)=decode_session(secret,raw)?;
    if exp<=chrono::Utc::now().timestamp(){return Err(ApiError::unauthorized());}
    Ok(id)
}

/// Verify the JWT with the REST issuer/audience/secret and return its expiry.
/// WS clients authenticate with a first frame; never put the token in a URI.
pub(crate) async fn authenticate_token(s: &AppState, raw: &str) -> Result<(i64,i64)> {
    if raw.is_empty() || raw.len()>4096 || raw.contains(char::is_whitespace) {
        return Err(ApiError::unauthorized());
    }
    let (id, exp)=decode_session(s.jwt_secret.as_slice(),raw)?;
    if exp<=chrono::Utc::now().timestamp(){return Err(ApiError::unauthorized());}
    let active=sqlx::query_scalar::<_,bool>("SELECT is_active FROM instamaps_v3.users WHERE id=$1")
        .bind(id).fetch_optional(&s.db).await?;
    if active!=Some(true){return Err(ApiError::unauthorized());}
    Ok((id,exp))
}

pub(crate) async fn viewer(s: &AppState, headers: &HeaderMap) -> Result<Option<i64>> {
    let Some(value) = headers.get(header::AUTHORIZATION) else { return Ok(None); };
    let value = value.to_str().map_err(|_|ApiError::unauthorized())?;
    let Some((kind, raw)) = value.split_once(' ') else { return Err(ApiError::unauthorized()); };
    if !kind.eq_ignore_ascii_case("bearer") || raw.is_empty() || raw.len()>4096 || raw.contains(char::is_whitespace) {
        return Err(ApiError::unauthorized());
    }
    let id = decode_id(s.jwt_secret.as_slice(), raw)?;
    let active = sqlx::query_scalar::<_, bool>("SELECT is_active FROM instamaps_v3.users WHERE id=$1")
        .bind(id).fetch_optional(&s.db).await?;
    if active != Some(true) { return Err(ApiError::unauthorized()); }
    Ok(Some(id))
}

pub(crate) async fn require_user(s: &AppState, headers: &HeaderMap) -> Result<i64> {
    viewer(s, headers).await?.ok_or_else(ApiError::unauthorized)
}

fn clean_email(raw: &str) -> Result<String> {
    let v = raw.trim().to_lowercase();
    let Some((local, domain)) = v.split_once('@') else { return Err(ApiError::bad("Invalid email")); };
    if v.len()>254 || local.is_empty() || local.len()>64 || !domain.contains('.') || domain.starts_with('.') ||
        domain.ends_with('.') || domain.contains('@') || v.contains(|c: char| c.is_whitespace() || c.is_control()) {
        return Err(ApiError::bad("Invalid email"));
    }
    Ok(v)
}

fn clean_username(raw: &str) -> Result<String> {
    let v = raw.trim();
    if !(1..=64).contains(&v.chars().count()) || !v.chars().all(|c| c.is_alphanumeric() || matches!(c,'_'|'-'|'.')) {
        return Err(ApiError::bad("Username must contain letters, numbers, dots, underscores or hyphens"));
    }
    Ok(v.to_owned())
}

fn clean_bio(raw: &str) -> Result<String> {
    let v = raw.trim();
    if v.chars().count()>2000 || v.chars().any(|c| c.is_control() && !matches!(c,'\n'|'\r'|'\t')) {
        return Err(ApiError::bad("Invalid bio"));
    }
    Ok(v.into())
}

#[derive(Deserialize)]
pub(crate) struct RegisterInput {
    email: String,
    username: String,
    password: String,
}
#[derive(Deserialize)]
struct LoginInput {
    #[serde(alias = "username")]
    email: String,
    password: String,
}
#[derive(Deserialize)]
pub(crate) struct ProfileInput {
    username: Option<String>,
    bio: Option<String>,
    avatar_url: Option<String>,
}

pub(crate) async fn register(State(s): State<AppState>, Json(body): Json<RegisterInput>) -> Result<(StatusCode, Json<Value>)> {
    let email = clean_email(&body.email)?;
    let username = clean_username(&body.username)?;
    if body.password.len()<8 || body.password.len()>128 { return Err(ApiError::bad("Password must contain 8–128 bytes")); }
    let permit = s.password_slots.clone().try_acquire_owned().map_err(|_| ApiError::busy())?;
    let hash = tokio::task::spawn_blocking(move || {
        let _permit=permit;
        hash_password(&body.password)
    }).await.map_err(|_| ApiError::internal())?.map_err(|_| ApiError::internal())?;
    let id: i64 = sqlx::query_scalar("INSERT INTO instamaps_v3.users (email,username,password_hash) VALUES ($1,$2,$3) RETURNING id")
        .bind(email).bind(username).bind(hash).fetch_one(&s.db).await?;
    Ok((StatusCode::CREATED, Json(auth_response(&s,id).await?)))
}

async fn parse_login(req: Request, s: &AppState) -> Result<LoginInput> {
    let ty = req.headers().get(header::CONTENT_TYPE).and_then(|v|v.to_str().ok()).unwrap_or_default().to_owned();
    if ty.starts_with("multipart/form-data") {
        let mut mp = Multipart::from_request(req, s).await.map_err(|_| ApiError::bad("Invalid login form"))?;
        let (mut email,mut password)=(None,None);
        while let Some(field)=mp.next_field().await.map_err(|_| ApiError::bad("Invalid login form"))? {
            let name=field.name().unwrap_or("").to_owned();
            let text=field.text().await.map_err(|_| ApiError::bad("Invalid login form"))?;
            if text.len()>512 { return Err(ApiError::bad("Invalid login form")); }
            match name.as_str() {
                "username"|"email" if email.is_none()=>email=Some(text),
                "password" if password.is_none()=>password=Some(text),
                _=>{}
            }
        }
        return Ok(LoginInput{email:email.ok_or(ApiError::bad("Missing email"))?,password:password.ok_or(ApiError::bad("Missing password"))?});
    }
    let bytes = to_bytes(req.into_body(),8192).await.map_err(|_|ApiError::bad("Invalid login request"))?;
    if ty.starts_with("application/json") {
        serde_json::from_slice(&bytes).map_err(|_|ApiError::bad("Invalid login JSON"))
    } else if ty.starts_with("application/x-www-form-urlencoded") {
        serde_urlencoded::from_bytes(&bytes).map_err(|_|ApiError::bad("Invalid login form"))
    } else { Err(ApiError::bad("Unsupported login content type")) }
}

pub(crate) async fn login(State(s): State<AppState>, req: Request) -> Result<Json<Value>> {
    let body = parse_login(req,&s).await?;
    let email = clean_email(&body.email).map_err(|_|ApiError::unauthorized())?;
    if body.password.is_empty() || body.password.len()>128 { return Err(ApiError::unauthorized()); }
    let row = sqlx::query("SELECT id,password_hash,is_active FROM instamaps_v3.users WHERE lower(email)=$1")
        .bind(email).fetch_optional(&s.db).await?;
    let (id, hash, active) = if let Some(row)=row {
        (row.try_get::<i64,_>("id")?,row.try_get::<String,_>("password_hash")?,row.try_get::<bool,_>("is_active")?)
    } else { (0,s.dummy_hash.to_string(),false) };
    let permit=s.password_slots.clone().try_acquire_owned().map_err(|_| ApiError::busy())?;
    let previous = hash.clone();
    let (verified,rehashed)=tokio::task::spawn_blocking(move || {
        let _permit=permit;
        let verified=verify_password(&body.password,&hash);
        let rehashed=if verified && hash.starts_with("$2") && body.password.len()<=72 {hash_password(&body.password).ok()} else {None};
        (verified,rehashed)
    }).await.map_err(|_|ApiError::internal())?;
    if !verified || !active || id==0 { return Err(ApiError::unauthorized()); }
    if let Some(new_hash)=rehashed {
        sqlx::query("UPDATE instamaps_v3.users SET password_hash=$1 WHERE id=$2 AND password_hash=$3")
            .bind(new_hash).bind(id).bind(previous).execute(&s.db).await?;
    }
    Ok(Json(auth_response(&s,id).await?))
}

async fn auth_response(s:&AppState,id:i64)->Result<Value>{
    Ok(json!({"access_token":token(s,id)?,"token_type":"bearer","user":profile(s,id,Some(id)).await?}))
}

async fn profile(s:&AppState,id:i64,viewer:Option<i64>)->Result<Value>{
    let row = sqlx::query("SELECT id,username,email,bio,avatar_url,created_at FROM instamaps_v3.users WHERE id=$1 AND is_active")
        .bind(id).fetch_optional(&s.db).await?.ok_or_else(ApiError::missing)?;
    let mut response = json!({
        "id": row.try_get::<i64,_>("id")?,
        "username": row.try_get::<String,_>("username")?,
        "bio": row.try_get::<String,_>("bio")?,
        "avatar_url": row.try_get::<Option<String>,_>("avatar_url")?,
        "created_at": row.try_get::<chrono::DateTime<chrono::Utc>,_>("created_at")?
    });
    let own=viewer==Some(id);
    if own { response["email"]=json!(row.try_get::<String,_>("email")?); }
    let vals=sqlx::query_scalar::<_,sqlx::types::Json<Value>>(
        "SELECT instamaps_v3.post_json(p.id,$2) FROM instamaps_v3.posts p WHERE p.author_id=$1 AND (p.status='published' OR $3) ORDER BY p.created_at DESC,p.id DESC LIMIT 50")
        .bind(id).bind(viewer.unwrap_or(0)).bind(own).fetch_all(&s.db).await?;
    response["posts"]=json!(vals.into_iter().map(|j|j.0).collect::<Vec<_>>());
    Ok(response)
}

pub(crate) async fn me(State(s): State<AppState>,headers:HeaderMap)->Result<Json<Value>>{
    let id=require_user(&s,&headers).await?;
    Ok(Json(profile(&s,id,Some(id)).await?))
}
pub(crate) async fn user(State(s): State<AppState>,headers:HeaderMap,Path(id):Path<i64>)->Result<Json<Value>>{
    let v=viewer(&s,&headers).await?;
    Ok(Json(profile(&s,id,v).await?))
}

pub(crate) async fn update_me(State(s):State<AppState>,headers:HeaderMap,Json(body):Json<ProfileInput>)->Result<Json<Value>> {
    let id=require_user(&s,&headers).await?;
    let username=body.username.as_deref().map(clean_username).transpose()?;
    let bio=body.bio.as_deref().map(clean_bio).transpose()?;
    let mut avatar=None;
    if let Some(v)=body.avatar_url {
        if v.is_empty() { avatar=Some(None); }
        else {
            let asset=v.strip_prefix("/media/").and_then(crate::media::parse_filename).ok_or(ApiError::bad("Avatar must be an owned uploaded image"))?;
            let owned=sqlx::query_scalar::<_,bool>("SELECT EXISTS(SELECT 1 FROM instamaps_v3.media WHERE id=$1 AND owner_id=$2 AND kind='image')")
                .bind(asset.0).bind(id).fetch_one(&s.db).await?;
            if !owned {return Err(ApiError::forbidden());}
            avatar=Some(Some(format!("/media/{}-thumb.jpg",asset.0)));
        }
    }
    let avatar_set=avatar.is_some();
    sqlx::query("UPDATE instamaps_v3.users SET username=coalesce($2,username),bio=coalesce($3,bio),avatar_url=CASE WHEN $4 THEN $5 ELSE avatar_url END,updated_at=now() WHERE id=$1")
        .bind(id).bind(username).bind(bio).bind(avatar_set).bind(avatar.flatten()).execute(&s.db).await?;
    Ok(Json(profile(&s,id,Some(id)).await?))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn bounded_fields() {
        assert!(clean_email(" person@EXAMPLE.org ").is_ok());
        assert!(clean_email("bad@@example.org").is_err());
        assert!(clean_username("Иван-01").is_ok());
        assert!(clean_username("a b").is_err());
    }
    #[test] fn password_hash_roundtrip() {
        let h=hash_password("test password 123").unwrap();
        assert_ne!(h,"test password 123");
        assert!(verify_password("test password 123",&h));
        assert!(!verify_password("wrong",&h));
    }
}

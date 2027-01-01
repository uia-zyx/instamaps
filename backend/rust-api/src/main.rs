mod auth;
mod storage;
mod albums;
mod search;
mod cache;
mod media;
mod media_jobs;
mod messages;
mod notifications;
mod post_reactions;
mod native_client;
mod social;
mod metrics;
mod posts;
mod telemetry;

use axum::{
    extract::{DefaultBodyLimit, State},
    http::{header, HeaderValue, StatusCode},
    middleware,
    response::{IntoResponse, Response},
    routing::{get, post},
    Json, Router,
};
use serde_json::{json, Value};
use sqlx::{postgres::PgPoolOptions, PgPool, Postgres, Transaction};
use std::{path::PathBuf, sync::Arc, time::Duration};
use tokio::sync::Semaphore;
use tower_http::set_header::SetResponseHeaderLayer;
use uuid::Uuid;

#[derive(Clone)]
pub(crate) struct AppState {
    pub db: PgPool,
    pub cache: Arc<cache::PublicCache>,
    pub messaging: Arc<messages::Messaging>,
    jwt_secret: Arc<Vec<u8>>,
    pub storage: Arc<storage::StorageRegistry>,
    pub metrics: Arc<metrics::Metrics>,
    pub password_slots: Arc<Semaphore>,
    pub media_slots: Arc<Semaphore>,
    pub dummy_hash: Arc<String>,
}

#[derive(Debug)]
pub(crate) struct ApiError(StatusCode, &'static str);
pub(crate) type Result<T> = std::result::Result<T, ApiError>;

impl ApiError {
    pub fn bad(msg: &'static str) -> Self { Self(StatusCode::BAD_REQUEST, msg) }
    pub fn unauthorized() -> Self { Self(StatusCode::UNAUTHORIZED, "Authentication required or invalid credentials") }
    pub fn forbidden() -> Self { Self(StatusCode::FORBIDDEN, "Permission denied") }
    pub fn missing() -> Self { Self(StatusCode::NOT_FOUND, "Not found") }
    pub fn conflict(msg: &'static str) -> Self { Self(StatusCode::CONFLICT, msg) }
    pub fn busy() -> Self { Self(StatusCode::TOO_MANY_REQUESTS, "Too many concurrent operations; retry later") }
    pub fn internal() -> Self { Self(StatusCode::INTERNAL_SERVER_ERROR, "Internal server error") }
}

impl IntoResponse for ApiError {
    fn into_response(self) -> Response {
        (self.0, [(header::CACHE_CONTROL, "no-store")], Json(json!({"detail":self.1}))).into_response()
    }
}
impl From<sqlx::Error> for ApiError {
    fn from(err: sqlx::Error) -> Self {
        if let sqlx::Error::Database(ref d) = err {
            if d.is_unique_violation() { return Self::conflict("Record already exists") }
            if d.is_foreign_key_violation() { return Self::bad("Referenced record does not exist") }
            if d.is_check_violation() { return Self::bad("Invalid input") }
        }
        tracing::error!(error_kind = "database", "Database operation failed");
        Self::internal()
    }
}

pub(crate) async fn enqueue(
    tx: &mut Transaction<'_, Postgres>,
    kind: &'static str,
    mut data: Value,
) -> Result<()> {
    let id = Uuid::new_v4();
    data["event_id"] = json!(id);
    data["type"] = json!(kind);
    // Persist only canonical active traceparent in the same transaction, never baggage or headers.
    let traceparent=telemetry::current_traceparent();
    sqlx::query("INSERT INTO public.instamaps_outbox(id,topic,payload,traceparent) VALUES ($1,$2,$3,$4)")
        .bind(id).bind(kind).bind(sqlx::types::Json(data)).bind(traceparent).execute(&mut **tx).await?;
    Ok(())
}

async fn live() -> Json<Value> { Json(json!({"status":"healthy"})) }
async fn ready(State(s): State<AppState>) -> Response {
    let ok = matches!(tokio::time::timeout(Duration::from_secs(2), sqlx::query_scalar::<_, i32>("SELECT 1").fetch_one(&s.db)).await, Ok(Ok(1)));
    let (status, body) = if ok { (StatusCode::OK, "healthy") } else { (StatusCode::SERVICE_UNAVAILABLE, "unhealthy") };
    (status, Json(json!({"status":body,"database":body}))).into_response()
}

fn routes(s: AppState) -> Router {
    let api = Router::new()
        .route("/health", get(ready))
        .route("/health/live", get(live))
        .route("/health/ready", get(ready))
        .route("/metrics", get(metrics::render))
        .route("/api/v1/auth/register", post(auth::register))
        .route("/api/v1/auth/login", post(auth::login))
        .route("/api/v1/auth/users/me", get(auth::me).patch(auth::update_me).put(auth::update_me))
        .route("/api/v1/users/me", get(auth::me).patch(auth::update_me).put(auth::update_me))
        .route("/api/v1/users/{id}", get(auth::user))
        .route("/api/v1/users/search", get(messages::search_users))
        .route("/api/v1/users/{id}/social", get(social::profile_social))
        .route("/api/v1/users/{id}/follow", post(social::follow_user).delete(social::unfollow_user))
        .route("/api/v1/users/{id}/followers", get(social::followers))
        .route("/api/v1/users/{id}/following", get(social::following))
        .route("/api/v1/users/me/bookmarks", get(social::bookmarks))
        .route("/api/v1/notifications",get(notifications::list))
        .route("/api/v1/notifications/read",post(notifications::mark_read).layer(DefaultBodyLimit::max(1024)))
        .route("/api/v1/conversations", get(messages::list_conversations).post(messages::create_conversation))
        .route("/api/v1/conversations/{id}/messages", get(messages::list_messages).post(messages::send_message))
        .route("/api/v1/conversations/{cid}/video-notes", post(media::upload_video_note).layer(DefaultBodyLimit::max(media::MAX_NOTE_UPLOAD + 1024 * 1024)))
        .route("/api/v1/conversations/{id}/messages/search", post(messages::search_messages).layer(DefaultBodyLimit::max(4096)))
        .route("/api/v1/conversations/{id}/messages/context", get(messages::message_context))
        .route("/api/v1/conversations/{id}/messages/{message_id}/reaction", axum::routing::put(messages::put_reaction).delete(messages::delete_reaction).layer(DefaultBodyLimit::max(1024)))
        .route("/api/v1/conversations/{id}/messages/{message_id}", axum::routing::patch(messages::edit_message).delete(messages::delete_message))
        .route("/api/v1/conversations/{id}/read", post(messages::mark_read))
        .route("/api/v1/messages/ws", get(messages::websocket))
        .route("/api/v1/posts", get(posts::list).post(posts::create))
        .route("/api/v1/posts/", get(posts::list).post(posts::create))
        .route("/api/v1/posts/{id}", get(posts::detail).patch(posts::update).put(posts::update).delete(posts::remove))
        .route("/api/v1/posts/{id}/like", post(posts::like).delete(posts::unlike))
        .route("/api/v1/posts/{id}/reaction", axum::routing::put(post_reactions::put).delete(post_reactions::remove).layer(DefaultBodyLimit::max(512)))
        .route("/api/v1/posts/{id}/comments", get(posts::comments).post(posts::comment))
        .route("/api/v1/posts/{id}/comments/{comment_id}", axum::routing::patch(social::edit_comment).delete(social::delete_comment))
        .route("/api/v1/posts/{id}/bookmark", get(social::bookmark_state).post(social::bookmark_post).delete(social::unbookmark_post))
        .route("/api/v1/search",post(search::search).layer(DefaultBodyLimit::max(8192)))
        .route("/api/v1/users/{id}/albums",get(albums::list))
        .route("/api/v1/albums",post(albums::create))
        .route("/api/v1/albums/{id}",get(albums::detail).patch(albums::update).delete(albums::remove))
        .route("/api/v1/albums/{album_id}/posts/{post_id}",axum::routing::put(albums::add_post).delete(albums::remove_post))
        .route("/api/v1/media", post(media::upload).layer(DefaultBodyLimit::max(media::MAX_UPLOAD + 1024 * 1024)))
        .route("/api/v1/media/jobs",post(media_jobs::submit).layer(DefaultBodyLimit::max(media::MAX_UPLOAD + 1024 * 1024)))
        .route("/api/v1/media/jobs/{id}",get(media_jobs::status))
        .route("/media/{filename}", get(media::serve))
        .fallback(|| async { ApiError::missing() })
        .layer(middleware::from_fn_with_state(s.clone(), metrics::observe))
        // Explicit normalized HTTP spans; no raw request URI, queries or credentials.
        .layer(middleware::from_fn(telemetry::observe))
        .layer(SetResponseHeaderLayer::if_not_present(header::CACHE_CONTROL, HeaderValue::from_static("no-store")))
        .layer(SetResponseHeaderLayer::if_not_present(header::X_CONTENT_TYPE_OPTIONS, HeaderValue::from_static("nosniff")))
        .layer(SetResponseHeaderLayer::if_not_present(header::REFERRER_POLICY, HeaderValue::from_static("same-origin")))
        .layer(middleware::from_fn(native_client::cors));
    api.with_state(s)
}

#[tokio::main]
async fn main() -> std::result::Result<(), Box<dyn std::error::Error>> {
    let tracer_provider=telemetry::init()?;
    let database = std::env::var("DATABASE_URL").map_err(|_| "DATABASE_URL required")?;
    let secret = std::env::var("JWT_SECRET").map_err(|_| "JWT_SECRET required")?;
    if secret.as_bytes().len()<32 { return Err("JWT_SECRET must be at least 32 bytes".into()); }
    let media_dir = PathBuf::from(std::env::var("MEDIA_DIR").unwrap_or_else(|_| "/data/media".into()));
    tokio::fs::create_dir_all(&media_dir).await?;
    let storage=Arc::new(storage::StorageRegistry::from_env(media_dir)?);
    let pool_max = std::env::var("DB_POOL_MAX").ok().and_then(|v| v.parse::<u32>().ok()).unwrap_or(12).clamp(2,64);
    let db = PgPoolOptions::new().max_connections(pool_max).acquire_timeout(Duration::from_secs(5))
        .after_connect(|conn, _| Box::pin(async move {
            sqlx::query("SET statement_timeout = '10s'").execute(conn).await?;
            Ok(())
        }))
        .connect(&database).await?;
    sqlx::migrate!().run(&db).await?;
    let dummy_hash = auth::hash_password("dummy password for constant work").map_err(|_|"password initialization failed")?;
    let messaging=Arc::new(messages::Messaging::new(db.clone()));
    let s = AppState { db, messaging, cache:Arc::new(cache::PublicCache::from_env()), jwt_secret: Arc::new(secret.into_bytes()), storage,
        metrics: Arc::new(metrics::Metrics::default()), password_slots: Arc::new(Semaphore::new(4)),
        media_slots: Arc::new(Semaphore::new(2)), dummy_hash: Arc::new(dummy_hash) };
    let addr = std::env::var("LISTEN_ADDR").unwrap_or_else(|_| "0.0.0.0:8000".into());
    let listener = tokio::net::TcpListener::bind(&addr).await?;
    tracing::info!(%addr, "InstaMaps Rust API ready");
    let served=axum::serve(listener, routes(s)).with_graceful_shutdown(shutdown()).await;
    telemetry::shutdown(tracer_provider).await;
    served?;
    Ok(())
}

async fn shutdown() {
    #[cfg(unix)] {
        let mut term = tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate()).expect("install SIGTERM handler");
        tokio::select! { _ = tokio::signal::ctrl_c() => {}, _ = term.recv() => {} }
    }
    #[cfg(not(unix))] { let _ = tokio::signal::ctrl_c().await; }
}

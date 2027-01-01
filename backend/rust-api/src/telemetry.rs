//! Optional, bounded OTLP/HTTP tracing. Deliberately only propagates W3C traceparent;
//! no request body, query, raw URL, token, user ID, baggage or tracestate crosses this boundary.

use axum::{
    extract::{MatchedPath, Request},
    http::{header::HeaderName, HeaderMap, HeaderValue, Method, Uri},
    middleware::Next,
    response::Response,
};
use opentelemetry::{
    trace::{Span as _, SpanContext, SpanId, SpanKind, Status, TraceContextExt, TraceFlags, TraceId, TraceState, Tracer as _, TracerProvider as _},
    Context, KeyValue,
};
use opentelemetry_otlp::{Protocol, WithExportConfig, WithHttpConfig};
use opentelemetry_sdk::{
    trace::{BatchConfigBuilder, BatchSpanProcessor, Sampler, SdkTracer, SdkTracerProvider},
    Resource,
};
use std::{sync::OnceLock,time::{Duration, Instant}};
use tracing_subscriber::{layer::SubscriberExt, util::SubscriberInitExt, EnvFilter, Layer};
use uuid::Uuid;

static REQUEST_TRACER: OnceLock<SdkTracer> = OnceLock::new();
const TRACEPARENT: &str = "traceparent";
const REQUEST_ID: HeaderName = HeaderName::from_static("x-request-id");

/// Canonical safe subset of W3C traceparent version 00, sampled bit only.
/// Ignore unknown versions, upper case, all-zero IDs and non-canonical flags.
fn parse_traceparent(raw:&str)->Option<SpanContext>{
    let b=raw.as_bytes();
    if b.len()!=55 || &b[..3]!=b"00-" || b[35]!=b'-' || b[52]!=b'-'
        || !b[3..35].iter().chain(b[36..52].iter()).all(|c|matches!(c,b'0'..=b'9'|b'a'..=b'f')) {
        return None;
    }
    let flags=match &b[53..55]{b"00"=>TraceFlags::default(),b"01"=>TraceFlags::SAMPLED,_=>return None};
    let trace_id=TraceId::from_hex(&raw[3..35]).ok()?;
    let span_id=SpanId::from_hex(&raw[36..52]).ok()?;
    let span=SpanContext::new(trace_id,span_id,flags,true,TraceState::default());
    span.is_valid().then_some(span)
}

fn parent_context(headers:&HeaderMap)->Option<Context>{
    if headers.get_all(TRACEPARENT).iter().count()!=1{return None;}
    let raw=headers.get(TRACEPARENT)?.to_str().ok()?;
    let sc=parse_traceparent(raw)?;
    Some(Context::new().with_remote_span_context(sc))
}

fn format_traceparent(sc:&SpanContext)->Option<String>{
    if !sc.is_valid(){return None;}
    Some(format!("00-{}-{}-{}",sc.trace_id(),sc.span_id(),if sc.is_sampled(){"01"}else{"00"}))
}

// Request-local canonical context survives nested libraries' spans and async polls.
// A disabled/missing SDK never synthesizes or forwards the upstream parent's ID as a child.
tokio::task_local! {
    static REQUEST_TRACEPARENT: Option<String>;
}

pub(crate) fn current_traceparent()->Option<String>{
    REQUEST_TRACEPARENT.try_with(Clone::clone).ok().flatten()
}

fn enabled()->bool{
    std::env::var("OTEL_TRACES_ENABLED").ok().is_some_and(|v|v.trim()=="1")
}

fn sampler()->Sampler{
    let ratio=std::env::var("OTEL_TRACES_SAMPLER_ARG").ok().and_then(|v|v.parse::<f64>().ok())
        .filter(|v|v.is_finite()&&(0.0..=1.0).contains(v)).unwrap_or(0.1);
    let name=std::env::var("OTEL_TRACES_SAMPLER").unwrap_or_else(|_|"parentbased_traceidratio".into());
    match name.as_str(){
        "always_on"=>Sampler::AlwaysOn,
        "always_off"=>Sampler::AlwaysOff,
        "traceidratio"=>Sampler::TraceIdRatioBased(ratio),
        "parentbased_always_on"=>Sampler::ParentBased(Box::new(Sampler::AlwaysOn)),
        "parentbased_always_off"=>Sampler::ParentBased(Box::new(Sampler::AlwaysOff)),
        _=>Sampler::ParentBased(Box::new(Sampler::TraceIdRatioBased(ratio))),
    }
}

/// OTLP signal-specific endpoint takes precedence; generic endpoint is a base URL.
/// Reject invalid endpoints instead of silently sending traces elsewhere.
fn endpoint()->Option<String>{
    let signal=std::env::var("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT").ok().filter(|v|!v.trim().is_empty());
    let resolved=match signal{
        Some(v)=>v.trim().to_owned(),
        None=>{
            let base=std::env::var("OTEL_EXPORTER_OTLP_ENDPOINT").ok().filter(|v|!v.trim().is_empty())
                .unwrap_or_else(||"http://127.0.0.1:4318".into());
            format!("{}/v1/traces",base.trim().trim_end_matches('/'))
        }
    };
    let uri=resolved.parse::<Uri>().ok()?;
    if !matches!(uri.scheme_str(),Some("http"|"https")) || uri.query().is_some()
        || uri.authority().is_none_or(|a|a.as_str().contains('@')){
        return None;
    }
    Some(resolved)
}

/// Called on a regular thread, not within the async request executor. Building an
/// exporter does not contact the collector; bounded, non-blocking batch submission
/// and a private worker thread isolate collector outages from API latency.
fn make_provider()->Option<SdkTracerProvider>{
    let endpoint=endpoint()?;
    let timeout=Duration::from_secs(3);
    let client=reqwest::blocking::Client::builder()
        .timeout(timeout).connect_timeout(Duration::from_secs(2))
        .redirect(reqwest::redirect::Policy::none()).no_proxy().build().ok()?;
    let exporter=opentelemetry_otlp::SpanExporter::builder().with_http()
        .with_http_client(client).with_protocol(Protocol::HttpBinary)
        .with_endpoint(endpoint).with_timeout(timeout).build().ok()?;
    let batch=BatchSpanProcessor::builder(exporter).with_batch_config(
        BatchConfigBuilder::default().with_max_queue_size(1024)
            .with_max_export_batch_size(128).with_scheduled_delay(Duration::from_secs(2)).build()
    ).build();
    Some(SdkTracerProvider::builder().with_span_processor(batch)
        .with_sampler(sampler())
        .with_max_attributes_per_span(12).with_max_events_per_span(0).with_max_links_per_span(0)
        .with_resource(Resource::builder_empty().with_service_name("instamaps-api").build())
        .build())
}

/// Preserve existing structured JSON logs. Only explicitly built SDK request spans
/// are sent into OpenTelemetry. No arbitrary library spans or error events.
pub(crate) fn init()->std::result::Result<Option<SdkTracerProvider>,Box<dyn std::error::Error>>{
    let desired=enabled();
    let provider=if desired{
        std::thread::spawn(make_provider).join().unwrap_or(None)
    }else{None};
    let logs=tracing_subscriber::fmt::layer().json().with_filter(
        EnvFilter::try_from_default_env().unwrap_or_else(|_|"info".into())
    );
    tracing_subscriber::registry().with(logs).try_init()?;
    if let Some(ref provider)=provider{
        let _=REQUEST_TRACER.set(provider.tracer("instamaps-api"));
        tracing::info!("OTLP request tracing enabled");
    }else if desired{
        tracing::warn!("OTLP tracing initialization failed; continuing without trace export");
    }
    Ok(provider)
}

pub(crate) async fn shutdown(provider:Option<SdkTracerProvider>){
    if let Some(provider)=provider{
        let _=tokio::task::spawn_blocking(move||{
            if provider.shutdown_with_timeout(Duration::from_secs(4)).is_err(){
                tracing::warn!("OTLP shutdown incomplete; pending traces may have been dropped");
            }
        }).await;
    }
}

fn method_name(method:&Method)->&'static str{
    match method.as_str(){"GET"=>"GET","POST"=>"POST","PATCH"=>"PATCH","PUT"=>"PUT","DELETE"=>"DELETE","OPTIONS"=>"OPTIONS","HEAD"=>"HEAD",_=>"_OTHER"}
}

/// The gateway already replaces request IDs. Accept only canonical hexadecimal/UUID
/// formats and otherwise generate our own, never log arbitrary header text.
fn request_id(headers:&HeaderMap)->String{
    if headers.get_all(&REQUEST_ID).iter().count()==1{
        if let Some(raw)=headers.get(&REQUEST_ID).and_then(|v|v.to_str().ok()){
            let hex=raw.len()==32 && raw.bytes().all(|c|matches!(c,b'0'..=b'9'|b'a'..=b'f'));
            let uuid=raw.len()==36 && Uuid::parse_str(raw).is_ok_and(|v|v.to_string()==raw);
            if hex||uuid{return raw.to_owned();}
        }
    }
    Uuid::new_v4().simple().to_string()
}

fn set_request_id(response:&mut Response,id:&str){
    // Always a canonical UUID/hex, not arbitrary request content.
    if let Ok(value)=HeaderValue::from_str(id){response.headers_mut().insert(REQUEST_ID,value);}
}

pub(crate) async fn observe(req:Request,next:Next)->Response{
    let route=req.extensions().get::<MatchedPath>().map(|r|r.as_str().to_owned()).unwrap_or_else(||"unmatched".into());
    let request_id=request_id(req.headers());
    if matches!(route.as_str(),"/health"|"/health/live"|"/health/ready"|"/metrics"){
        let mut response=next.run(req).await;set_request_id(&mut response,&request_id);return response;
    }
    let method=method_name(req.method());
    let parent=parent_context(req.headers()).unwrap_or_else(Context::new);
    let started=Instant::now();
    // Explicit SDK span, with canonical upstream context and only allowlisted metadata.
    // Do not infer request identity through tracing::Span::current() inside a handler.
    let mut span=REQUEST_TRACER.get().map(|tracer|
        tracer.span_builder(format!("{method} {route}"))
            .with_kind(SpanKind::Server)
            .with_attributes([KeyValue::new("http.request.method",method),KeyValue::new("http.route",route.clone())])
            .start_with_context(tracer,&parent));
    let canonical=span.as_ref().and_then(|s|format_traceparent(s.span_context()));
    let upstream=parent.span();
    let upstream_context=upstream.span_context();
    if upstream_context.is_valid() && enabled(){
        let same_trace=span.as_ref().is_some_and(|s|s.span_context().trace_id()==upstream_context.trace_id());
        let sampling_matches=span.as_ref().is_some_and(|s|s.span_context().is_sampled()==upstream_context.is_sampled());
        if canonical.is_none()||!same_trace||!sampling_matches{
            tracing::warn!(target:"instamaps.request",span_valid=canonical.is_some(),same_trace,sampling_matches,"Trace context propagation mismatch");
        }
    }
    let mut response=REQUEST_TRACEPARENT.scope(canonical,next.run(req)).await;
    let status=response.status();
    let trace_id=span.as_ref().filter(|s|s.span_context().is_valid()).map(|s|s.span_context().trace_id().to_string());
    if let Some(s)=span.as_mut(){
        s.set_attribute(KeyValue::new("http.response.status_code",i64::from(status.as_u16())));
        if status.is_server_error(){
            s.set_attribute(KeyValue::new("error.type","http_5xx"));
            s.set_status(Status::error("http_5xx"));
        }
        s.end();
    }
    let duration_ms=started.elapsed().as_secs_f64()*1000.0;
    if status.is_server_error(){
        tracing::warn!(target:"instamaps.request",%method,%route,status=status.as_u16(),%request_id,trace_id=?trace_id,duration_ms,"HTTP request failed");
    }else{
        tracing::debug!(target:"instamaps.request",%method,%route,status=status.as_u16(),%request_id,trace_id=?trace_id,duration_ms,"HTTP request completed");
    }
    set_request_id(&mut response,&request_id);
    response
}

#[cfg(test)]
mod tests{
    use super::*;
    const GOOD:&str="00-0123456789abcdef0123456789abcdef-0123456789abcdef-01";
    #[test]fn traceparent_is_canonical(){
        let context=parse_traceparent(GOOD).unwrap();
        assert!(context.is_remote() && context.is_sampled());
        assert_eq!(format_traceparent(&context).as_deref(),Some(GOOD));
        let unsampled=parse_traceparent(&format!("{}00",&GOOD[..53])).unwrap();
        assert_eq!(unsampled.trace_id(),context.trace_id());
        assert!(!unsampled.is_sampled());
        for v in [
            "00-00000000000000000000000000000000-0123456789abcdef-01",
            "00-0123456789abcdef0123456789abcdef-0000000000000000-01",
            "00-0123456789abcdef0123456789abcdef-0123456789abcdef-02",
            "01-0123456789abcdef0123456789abcdef-0123456789abcdef-01",
            "00-0123456789ABCDEF0123456789abcdef-0123456789abcdef-01",
            "00-0123456789abcdef0123456789abcdef-0123456789abcdef-01-extra",
            "00-0123456789abcdef0123456789abcdef-0123456789abcde☃-01",
            "bad"
        ]{assert!(parse_traceparent(v).is_none(),"{v}");}
    }
    #[test]fn only_single_header_is_accepted(){
        let mut h=HeaderMap::new();h.insert(TRACEPARENT,GOOD.parse().unwrap());
        h.insert("tracestate","secret=ignored".parse().unwrap());
        h.insert("baggage","name=ignored".parse().unwrap());
        let cx=parent_context(&h).unwrap();
        assert_eq!(cx.span().span_context().trace_state().header(),"");
        h.append(TRACEPARENT,GOOD.parse().unwrap());
        assert!(parent_context(&h).is_none());
    }
    #[tokio::test]async fn sdk_request_span_propagates_child_context_across_await(){
        use tracing::Instrument as _;
        let provider=SdkTracerProvider::builder()
            .with_sampler(Sampler::ParentBased(Box::new(Sampler::TraceIdRatioBased(0.0))))
            .build();
        let tracer=provider.tracer("test-sdk");
        for flags in ["01","00"]{
            let parent=parse_traceparent(&format!("{}{flags}",&GOOD[..53])).unwrap();
            let cx=Context::new().with_remote_span_context(parent.clone());
            let mut span=tracer.span_builder("POST /api/v1/posts").with_kind(SpanKind::Server)
                .with_attributes([KeyValue::new("http.request.method","POST"),KeyValue::new("http.route","/api/v1/posts")])
                .start_with_context(&tracer,&cx);
            let canonical=format_traceparent(span.span_context()).unwrap();
            let child=parse_traceparent(&canonical).unwrap();
            assert_eq!(child.trace_id(),parent.trace_id());
            assert_ne!(child.span_id(),parent.span_id());
            assert_eq!(child.is_sampled(),parent.is_sampled());
            REQUEST_TRACEPARENT.scope(Some(canonical.clone()),async {
                tokio::task::yield_now().await;
                let unrelated=tracing::info_span!("unrelated_dependency");
                async {assert_eq!(current_traceparent().as_deref(),Some(canonical.as_str()));}
                    .instrument(unrelated).await;
            }).await;
            span.end();
            assert_eq!(current_traceparent(),None);
        }
        REQUEST_TRACEPARENT.scope(None,async {assert_eq!(current_traceparent(),None);}).await;
    }
    #[test]fn request_ids_are_bounded(){
        let mut h=HeaderMap::new();
        h.insert(REQUEST_ID,"d151503a0d223ba472349bf3b94d7a09".parse().unwrap());
        assert_eq!(request_id(&h),"d151503a0d223ba472349bf3b94d7a09");
        h.insert(REQUEST_ID,"Authorization: secret@example.test".parse().unwrap());
        let generated=request_id(&h);assert!(generated.len()==32&&Uuid::parse_str(&generated).is_ok());
    }
}

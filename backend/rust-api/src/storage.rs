//! Operator-configured immutable media stores. Clients never supply endpoints,
//! credentials, bucket names or object keys. All reads remain behind API auth.
use std::{collections::HashMap, fmt, path::{Path,PathBuf}, sync::Arc, time::Duration};
use bytes::Bytes;
use object_store::{aws::AmazonS3Builder, path::Path as ObjectPath, ClientOptions, ObjectStore, PutPayload};
use serde::Deserialize;
use tokio::io::{AsyncReadExt,AsyncSeekExt};
use uuid::Uuid;

pub(crate) const MAX_RANGE:u64=8*1024*1024;
const MAX_FILE:u64=512*1024*1024;
const MAX_STORES:usize=16;
#[derive(Debug,Clone,Copy,PartialEq,Eq)]
pub(crate) enum StorageError { InvalidConfig, InvalidKey, UnknownStore, NotFound, TooLarge, InvalidRange, Unavailable }
impl fmt::Display for StorageError {fn fmt(&self,f:&mut fmt::Formatter<'_>)->fmt::Result{f.write_str(match self{ Self::InvalidConfig=>"invalid media storage configuration",Self::InvalidKey=>"invalid media key",Self::UnknownStore=>"media store not configured",Self::NotFound=>"media not found",Self::TooLarge=>"media exceeds storage size limit",Self::InvalidRange=>"invalid media range",Self::Unavailable=>"media store unavailable"})}}
impl std::error::Error for StorageError{}
impl StorageError { pub(crate) fn is_not_found(self)->bool{self==Self::NotFound} }
fn io_error(e:std::io::Error)->StorageError{if e.kind()==std::io::ErrorKind::NotFound{StorageError::NotFound}else{StorageError::Unavailable}}
fn object_error(operation:&'static str,e:object_store::Error)->StorageError{
    // Provider errors can contain private object keys, endpoints, credentials
    // or response bodies. Record only finite typed labels, never their Display.
    let (class,result)=match e{
        object_store::Error::NotFound{..}=>("not_found",StorageError::NotFound),
        object_store::Error::Unauthenticated{..}=>("unauthenticated",StorageError::Unavailable),
        object_store::Error::PermissionDenied{..}=>("permission_denied",StorageError::Unavailable),
        object_store::Error::NotSupported{..}|object_store::Error::NotImplemented=>("not_supported",StorageError::Unavailable),
        object_store::Error::Precondition{..}|object_store::Error::AlreadyExists{..}=>("precondition",StorageError::Unavailable),
        _=>("provider_or_transport",StorageError::Unavailable),
    };
    if result!=StorageError::NotFound||operation=="put"||operation=="multipart_begin"{
        tracing::warn!(target:"instamaps_api::storage",storage_operation=operation,storage_error_class=class,"Remote media storage operation failed");
    }
    result
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RemoteConfig{
    endpoint:String,bucket:String,region:String,access_key_env:String,secret_key_env:String,
    #[serde(default)] token_env:Option<String>,
    #[serde(default)] allow_http:bool,
    #[serde(default)] virtual_hosted_style:bool,
}
fn valid_id(id:&str)->bool{!id.is_empty()&&id.len()<=32&&id.bytes().all(|c|c.is_ascii_lowercase()||c.is_ascii_digit()||c==b'-'||c==b'_')}
fn valid_env(name:&str)->bool{name.starts_with("MEDIA_")&&name.len()<=128&&name.bytes().all(|c|c.is_ascii_uppercase()||c.is_ascii_digit()||c==b'_')}
fn credential(name:&str)->Result<String,StorageError>{if !valid_env(name){return Err(StorageError::InvalidConfig)};std::env::var(name).ok().filter(|v|!v.is_empty()&&v.len()<=8192).ok_or(StorageError::InvalidConfig)}
fn valid_bucket(bucket:&str)->bool{(3..=63).contains(&bucket.len())&&bucket.as_bytes().first().is_some_and(|c|c.is_ascii_lowercase()||c.is_ascii_digit())&&bucket.as_bytes().last().is_some_and(|c|c.is_ascii_lowercase()||c.is_ascii_digit())&&bucket.bytes().all(|c|c.is_ascii_lowercase()||c.is_ascii_digit()||c==b'-'||c==b'.')&&!bucket.contains("..")&&bucket.parse::<std::net::IpAddr>().is_err()}
pub(crate) fn valid_key(key:&str)->bool{
    let Some(stem)=key.strip_suffix("-preview.jpg").or_else(||key.strip_suffix("-thumb.jpg")).or_else(||key.strip_suffix(".jpg")).or_else(||key.strip_suffix(".mp4")) else{return false};
    Uuid::parse_str(stem).is_ok_and(|id|id.to_string()==stem)
}
// Raw staged upload keys are internal-only. media::parse_filename accepts
// only canonical JPEG/MP4 variants, so no HTTP request can retrieve a raw key.
fn valid_raw_key(key:&str)->bool{
    key.strip_suffix("-raw.upload").is_some_and(|stem|Uuid::parse_str(stem).is_ok_and(|id|id.to_string()==stem))
}
fn parse_remote(config:RemoteConfig)->Result<Arc<dyn ObjectStore>,StorageError>{
    let url=reqwest::Url::parse(&config.endpoint).map_err(|_|StorageError::InvalidConfig)?;
    if !(url.scheme()=="https"||config.allow_http&&url.scheme()=="http")||url.host_str().is_none()||!url.username().is_empty()||url.password().is_some()||url.query().is_some()||url.fragment().is_some()||url.path()!="/"||!valid_bucket(&config.bucket)||!valid_id(&config.region){return Err(StorageError::InvalidConfig)}
    let key=credential(&config.access_key_env)?;let secret=credential(&config.secret_key_env)?;
    let mut builder=remote_builder(&config,url.as_str().trim_end_matches('/'),key,secret);
    if let Some(token)=config.token_env{builder=builder.with_token(credential(&token)?);}
    Ok(Arc::new(builder.build().map_err(|_|StorageError::InvalidConfig)?))
}
fn remote_builder(config:&RemoteConfig,endpoint:&str,key:String,secret:String)->AmazonS3Builder{
    // with_client_options replaces *all* previous client options, including
    // with_allow_http. Put the explicit opt-in on the final options object.
    // Otherwise an HTTP endpoint passes validation but every S3 request is
    // rejected by the HTTPS-only transport before reaching the server.
    let client=ClientOptions::new().with_connect_timeout(Duration::from_secs(5)).with_timeout(Duration::from_secs(60)).with_allow_http(config.allow_http);
    AmazonS3Builder::new().with_endpoint(endpoint).with_bucket_name(config.bucket.clone()).with_region(config.region.clone()).with_access_key_id(key).with_secret_access_key(secret).with_virtual_hosted_style_request(config.virtual_hosted_style).with_client_options(client)
}
#[derive(Clone)]
pub(crate) struct StorageRegistry{local:PathBuf,remotes:HashMap<String,Arc<dyn ObjectStore>>,default:String}
impl StorageRegistry {
    pub(crate) fn from_env(media_dir:PathBuf)->Result<Self,StorageError>{
        let raw=std::env::var("MEDIA_STORES_JSON").ok().filter(|v|!v.trim().is_empty()).unwrap_or_else(||"{}".into());
        let default=std::env::var("MEDIA_DEFAULT_STORE").ok().filter(|v|!v.trim().is_empty()).unwrap_or_else(||"local".into());
        Self::from_config(media_dir,&raw,&default)
    }
    fn from_config(local:PathBuf,raw:&str,default:&str)->Result<Self,StorageError>{
        if raw.len()>32768{return Err(StorageError::InvalidConfig)}
        let config:HashMap<String,RemoteConfig>=serde_json::from_str(raw).map_err(|_|StorageError::InvalidConfig)?;
        if config.len()>MAX_STORES||!valid_id(default){return Err(StorageError::InvalidConfig)}
        let mut remotes=HashMap::new();for(id,remote)in config{if !valid_id(&id)||id=="local"{return Err(StorageError::InvalidConfig)}remotes.insert(id,parse_remote(remote)?);}
        if default!="local"&&!remotes.contains_key(default){return Err(StorageError::InvalidConfig)}
        Ok(Self{local,remotes,default:default.into()})
    }
    pub(crate) fn default_id(&self)->&str{&self.default}
    pub(crate) fn contains(&self,id:&str)->bool{id=="local"||self.remotes.contains_key(id)}
    fn remote(&self,id:&str)->Result<&Arc<dyn ObjectStore>,StorageError>{self.remotes.get(id).ok_or(StorageError::UnknownStore)}
    fn key(&self,key:&str)->Result<ObjectPath,StorageError>{if !valid_key(key)&&!valid_raw_key(key){return Err(StorageError::InvalidKey)};Ok(ObjectPath::from(key))}
    async fn local_metadata(&self,key:&str)->Result<std::fs::Metadata,StorageError>{
        let m=tokio::fs::symlink_metadata(self.local.join(key)).await.map_err(io_error)?;
        if !m.file_type().is_file(){return Err(StorageError::NotFound)} Ok(m)
    }
    pub(crate) async fn head_len(&self,store_id:&str,key:&str)->Result<u64,StorageError>{
        let path=self.key(key)?;
        if store_id=="local"{Ok(self.local_metadata(key).await?.len())}else{Ok(self.remote(store_id)?.head(&path).await.map_err(|e|object_error("head",e))?.size)}
    }
    pub(crate) async fn get_range(&self,store_id:&str,key:&str,start:u64,end_exclusive:u64)->Result<Bytes,StorageError>{
        let path=self.key(key)?;
        let n=end_exclusive.checked_sub(start).filter(|n|*n>0&&*n<=MAX_RANGE).ok_or(StorageError::InvalidRange)?;
        if store_id=="local"{
            let m=self.local_metadata(key).await?; if end_exclusive>m.len(){return Err(StorageError::InvalidRange)}
            let mut f=tokio::fs::File::open(self.local.join(key)).await.map_err(io_error)?;
            f.seek(std::io::SeekFrom::Start(start)).await.map_err(io_error)?;let mut data=vec![0;n as usize];f.read_exact(&mut data).await.map_err(io_error)?;Ok(Bytes::from(data))
        }else{
            let b=self.remote(store_id)?.get_range(&path,start..end_exclusive).await.map_err(|e|object_error("get_range",e))?;
            if b.len() as u64!=n{return Err(StorageError::InvalidRange)} Ok(b)
        }
    }
    pub(crate) async fn put_file(&self,store_id:&str,key:&str,source:&Path)->Result<(),StorageError>{
        let path=self.key(key)?;let meta=tokio::fs::symlink_metadata(source).await.map_err(io_error)?;
        if !meta.file_type().is_file(){return Err(StorageError::InvalidKey)};let len=meta.len();if len==0||len>MAX_FILE{return Err(StorageError::TooLarge)}
        if store_id=="local"{
            // Caller may already have atomically staged the exact local filename.
            let dest=self.local.join(key);if source==dest{return Ok(())}
            let tmp=self.local.join(format!(".upload-{}",Uuid::new_v4()));
            let result=async{let size=tokio::fs::copy(source,&tmp).await.map_err(io_error)?;if size!=len{return Err(StorageError::Unavailable)}if valid_raw_key(key){tokio::fs::File::open(&tmp).await.map_err(io_error)?.sync_all().await.map_err(io_error)?;}tokio::fs::rename(&tmp,dest).await.map_err(io_error)?;if valid_raw_key(key){tokio::fs::File::open(&self.local).await.map_err(io_error)?.sync_all().await.map_err(io_error)?;}Ok(())}.await;
            if result.is_err(){let _=tokio::fs::remove_file(tmp).await;}return result;
        }
        let remote=self.remote(store_id)?;let mut input=tokio::fs::File::open(source).await.map_err(io_error)?;
        if len<=MAX_RANGE{let mut buf=vec![0;len as usize];input.read_exact(&mut buf).await.map_err(io_error)?;remote.put(&path,PutPayload::from(Bytes::from(buf))).await.map_err(|e|object_error("put",e))?;return Ok(())}
        // S3 multipart (8MiB, non-final parts >=5MiB), bounded memory, serial upload.
        let mut upload=remote.put_multipart(&path).await.map_err(|e|object_error("multipart_begin",e))?;
        let outcome=async{let mut remaining=len;while remaining>0{let n=remaining.min(MAX_RANGE);let mut buf=vec![0;n as usize];input.read_exact(&mut buf).await.map_err(io_error)?;upload.put_part(PutPayload::from(Bytes::from(buf))).await.map_err(|e|object_error("multipart_part",e))?;remaining-=n;}upload.complete().await.map_err(|e|object_error("multipart_complete",e))?;Ok(())}.await;
        if outcome.is_err(){let _=upload.abort().await;}outcome
    }
    pub(crate) async fn delete(&self,store_id:&str,key:&str)->Result<(),StorageError>{
        let path=self.key(key)?;let r=if store_id=="local"{tokio::fs::remove_file(self.local.join(key)).await.map_err(io_error)}else{self.remote(store_id)?.delete(&path).await.map_err(|e|object_error("delete",e))};
        match r{Err(StorageError::NotFound)=>Ok(()),r=>r}
    }
}

#[cfg(test)]mod tests{
use super::*;
#[test]fn keys_and_registry(){let id=Uuid::new_v4();assert!(valid_raw_key(&format!("{id}-raw.upload")));assert!(!valid_key(&format!("{id}-raw.upload")));assert!(!valid_raw_key("../raw.upload"));for suffix in [".jpg","-preview.jpg","-thumb.jpg",".mp4"]{assert!(valid_key(&format!("{id}{suffix}")));}for key in ["../escape.jpg","x.mp4","x.jpg","","/abc.jpg"]{assert!(!valid_key(key));}assert!(StorageRegistry::from_config(PathBuf::from("/tmp"),"{}","local").is_ok());assert!(StorageRegistry::from_config(PathBuf::from("/tmp"),"{}","unknown").is_err());assert!(StorageRegistry::from_config(PathBuf::from("/tmp"),"[]","local").is_err());}
#[tokio::test]async fn local_roundtrip_and_bounded_ranges(){let dir=std::env::temp_dir().join(format!("instamaps-store-test-{}",Uuid::new_v4()));tokio::fs::create_dir(&dir).await.unwrap();let store=StorageRegistry::from_config(dir.clone(),"{}","local").unwrap();let key=format!("{}.mp4",Uuid::new_v4());let src=dir.join("staged");tokio::fs::write(&src,b"abcdef").await.unwrap();store.put_file("local",&key,&src).await.unwrap();assert_eq!(store.head_len("local",&key).await.unwrap(),6);assert_eq!(&store.get_range("local",&key,1,4).await.unwrap()[..],b"bcd");assert_eq!(store.get_range("local",&key,1,99).await.unwrap_err(),StorageError::InvalidRange);assert_eq!(store.head_len("unknown",&key).await.unwrap_err(),StorageError::UnknownStore);store.delete("local",&key).await.unwrap();store.delete("local",&key).await.unwrap();assert_eq!(store.head_len("local",&key).await.unwrap_err(),StorageError::NotFound);tokio::fs::remove_dir_all(dir).await.unwrap();}
#[tokio::test]
async fn explicit_http_opt_in_reaches_signed_s3_put(){
    use object_store::{aws::AmazonS3ConfigKey,ClientConfigKey,RetryConfig};
    use tokio::{io::AsyncWriteExt,net::TcpListener,time::timeout};
    let listener=TcpListener::bind("127.0.0.1:0").await.unwrap();
    let endpoint=format!("http://{}",listener.local_addr().unwrap());
    let mut cfg=RemoteConfig{endpoint:endpoint.clone(),bucket:"test-media".into(),region:"us-east-1".into(),access_key_env:"MEDIA_TEST_ACCESS".into(),secret_key_env:"MEDIA_TEST_SECRET".into(),token_env:None,allow_http:true,virtual_hosted_style:false};
    let builder=remote_builder(&cfg,&endpoint,"fixture-key".into(),"fixture-secret".into())
        .with_retry(RetryConfig{max_retries:0,..Default::default()});
    let policy=AmazonS3ConfigKey::Client(ClientConfigKey::AllowHttp);
    assert_eq!(builder.get_config_value(&policy).as_deref(),Some("true"));
    cfg.allow_http=false;
    assert_eq!(remote_builder(&cfg,&endpoint,"fixture-key".into(),"fixture-secret".into()).get_config_value(&policy).as_deref(),Some("false"));
    assert!(matches!(parse_remote(cfg),Err(StorageError::InvalidConfig)));
    let key="d0c493c1-9439-4695-9620-2ec41bea03ee.jpg";
    let server=tokio::spawn(async move{
        let (mut socket,_)=listener.accept().await.unwrap();
        let mut bytes=Vec::new();
        let header_end=loop{
            let mut chunk=[0;512];
            let n=socket.read(&mut chunk).await.unwrap();
            assert!(n>0&&bytes.len()+n<=8192);
            bytes.extend_from_slice(&chunk[..n]);
            if let Some(i)=bytes.windows(4).position(|w|w==b"\r\n\r\n"){break i+4;}
        };
        let headers=std::str::from_utf8(&bytes[..header_end]).unwrap().to_ascii_lowercase();
        assert!(headers.starts_with(&format!("put /test-media/{key} http/1.1\r\n")));
        assert!(headers.contains("\r\nauthorization: aws4-hmac-sha256 "));
        assert!(headers.contains("\r\nx-amz-content-sha256: "));
        assert!(headers.contains("\r\ncontent-length: 6\r\n"));
        while bytes.len()<header_end+6{let mut chunk=[0;6];let n=socket.read(&mut chunk).await.unwrap();assert!(n>0);bytes.extend_from_slice(&chunk[..n]);}
        assert_eq!(&bytes[header_end..],b"abcdef");
        socket.write_all(b"HTTP/1.1 200 OK\r\nETag: \"fixture-etag\"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n").await.unwrap();
    });
    let dir=std::env::temp_dir().join(format!("instamaps-http-test-{}",Uuid::new_v4()));
    tokio::fs::create_dir(&dir).await.unwrap();
    let file=dir.join("fixture");tokio::fs::write(&file,b"abcdef").await.unwrap();
    let registry=StorageRegistry{local:dir.clone(),remotes:HashMap::from([("dev".to_owned(),Arc::new(builder.build().unwrap()) as Arc<dyn ObjectStore>)]),default:"dev".into()};
    let result=timeout(Duration::from_secs(5),registry.put_file("dev",key,&file)).await;
    tokio::fs::remove_dir_all(&dir).await.unwrap();
    result.expect("HTTP test timeout").expect("signed HTTP PUT must reach fixture");
    timeout(Duration::from_secs(5),server).await.unwrap().unwrap();
}

}

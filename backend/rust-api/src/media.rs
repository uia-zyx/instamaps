use crate::{auth,enqueue,ApiError,AppState,Result};
use axum::{
    body::Body,
    extract::{Multipart,Path,State},
    http::{header,HeaderMap,StatusCode},
    response::{IntoResponse,Response},
    Json,
};
use image::{codecs::jpeg::JpegEncoder,DynamicImage,GenericImageView,ImageFormat,ImageReader,Limits};
use serde_json::{json,Value};
use std::{io::{Cursor,Write},path::{Path as FsPath,PathBuf},process::{Command,Stdio},time::{Duration,Instant}};
use tokio::io::AsyncWriteExt;
use uuid::Uuid;

pub(crate) const MAX_UPLOAD:usize=64*1024*1024;
pub(crate) const MAX_NOTE_UPLOAD:usize=32*1024*1024;
const MAX_NOTE_DURATION_MS:i32=60_000;
const MAX_PHOTO_UPLOAD:usize=16*1024*1024;
const MAX_VIDEO_DURATION:f64=120.0;
const MAX_INPUT_SIDE:u32=8192;
const MAX_INPUT_PIXELS:u64=24_000_000;
const MAX_FULL_SIDE:u32=4096;

#[derive(Clone,Copy,Debug,PartialEq,Eq)]
pub(crate) enum Variant { Full,Preview,Thumb,Video }
impl Variant {
    fn suffix(self)->&'static str{
        match self {Self::Full=>".jpg",Self::Preview=>"-preview.jpg",Self::Thumb=>"-thumb.jpg",Self::Video=>".mp4"}
    }
}
pub(crate) fn parse_filename(filename:&str)->Option<(Uuid,Variant)> {
    let (stem,variant)=if let Some(s)=filename.strip_suffix("-thumb.jpg"){(s,Variant::Thumb)}
    else if let Some(s)=filename.strip_suffix("-preview.jpg"){(s,Variant::Preview)}
    else if let Some(s)=filename.strip_suffix(".mp4"){(s,Variant::Video)}
    else {(filename.strip_suffix(".jpg")?,Variant::Full)};
    let id=Uuid::parse_str(stem).ok()?;
    // Canonical names only, disallow separators, encoding, compact forms or paths.
    if stem!=id.to_string(){return None;}
    Some((id,variant))
}
fn name(id:Uuid,variant:Variant)->String{format!("{id}{}",variant.suffix())}
struct MediaInfo { width:i32,height:i32,duration_ms:Option<i32> }
impl MediaInfo {
    fn kind(&self)->&'static str { if self.duration_ms.is_some() {"video"} else {"image"} }
    fn mime(&self)->&'static str { if self.duration_ms.is_some() {"video/mp4"} else {"image/jpeg"} }
    fn full(&self)->Variant { if self.duration_ms.is_some() {Variant::Video} else {Variant::Full} }
    fn response(&self,id:Uuid)->Value {
        let full_url=format!("/media/{}",name(id,self.full()));
        json!({"id":id,"thumb_url":format!("/media/{}",name(id,Variant::Thumb)),
            "preview_url":format!("/media/{}",name(id,Variant::Preview)),"full_url":full_url,
            "kind":self.kind(),"mime_type":self.mime(),"width":self.width,"height":self.height,"projection":"flat",
            "duration_ms":self.duration_ms,"video_url":if self.duration_ms.is_some(){Some(full_url)}else{None}})
    }
}
/// Private, never served directory; drop removes incomplete uploads on error or cancellation.
struct TempUpload(PathBuf);
impl TempUpload {
    fn create()->Result<Self>{
        let path=std::env::temp_dir().join(format!("instamaps-upload-{}",Uuid::new_v4()));
        let mut builder=std::fs::DirBuilder::new();
        #[cfg(unix)] { use std::os::unix::fs::DirBuilderExt; builder.mode(0o700); }
        builder.create(&path).map_err(|_|ApiError::internal())?;
        Ok(Self(path))
    }
}
impl Drop for TempUpload {fn drop(&mut self){let _=std::fs::remove_dir_all(&self.0);}}
fn decode_photo(bytes:&[u8])->Result<DynamicImage>{
    let reader=ImageReader::new(Cursor::new(bytes)).with_guessed_format().map_err(|_| ApiError::bad("Invalid image"))?;
    let format=reader.format().ok_or(ApiError::bad("Unsupported image format"))?;
    if !matches!(format,ImageFormat::Jpeg|ImageFormat::Png|ImageFormat::WebP){return Err(ApiError::bad("Only JPEG, PNG and WebP are supported"));}
    let (width,height)=reader.into_dimensions().map_err(|_|ApiError::bad("Invalid image dimensions"))?;
    if width==0 || height==0 || width>MAX_INPUT_SIDE || height>MAX_INPUT_SIDE || u64::from(width)*u64::from(height)>MAX_INPUT_PIXELS{
        return Err(ApiError::bad("Image exceeds dimension/pixel limits"));
    }
    let mut reader=ImageReader::with_format(Cursor::new(bytes),format);
    let mut limits=Limits::default();
    limits.max_image_width=Some(MAX_INPUT_SIDE);
    limits.max_image_height=Some(MAX_INPUT_SIDE);
    limits.max_alloc=Some(192*1024*1024);
    reader.limits(limits);
    reader.decode().map_err(|_|ApiError::bad("Image decoding failed"))
}
fn encode_jpg(img:&DynamicImage,side:u32,quality:u8)->Result<(Vec<u8>,u32,u32)>{
    // Do not upscale. Re-encode pixels only, never original bytes or EXIF/GPS metadata.
    let scaled=if img.width()>side || img.height()>side {img.resize(side,side,image::imageops::FilterType::Lanczos3)} else {img.clone()};
    let rgb=scaled.to_rgb8();
    let (w,h)=rgb.dimensions();
    let mut buf=Vec::new();
    JpegEncoder::new_with_quality(&mut buf,quality).encode_image(&rgb).map_err(|_|ApiError::internal())?;
    Ok((buf,w,h))
}
fn file_write(path:&FsPath,bytes:&[u8])->std::io::Result<()>{
    let mut file=std::fs::OpenOptions::new().create_new(true).write(true).open(path)?;
    if let Err(e)=file.write_all(bytes).and_then(|_|file.sync_all()) {
        drop(file);
        let _=std::fs::remove_file(path);
        return Err(e);
    }
    Ok(())
}
fn persist_photo(dir:&FsPath,id:Uuid,bytes:&[u8])->Result<(i32,i32)> {
    let image=decode_photo(bytes)?;
    let mut created=Vec::new();
    let mut dimensions=(0,0);
    for (v,side,quality) in [(Variant::Full,MAX_FULL_SIDE,89),(Variant::Preview,1280,84),(Variant::Thumb,400,80)] {
        let result=encode_jpg(&image,side,quality).and_then(|(encoded,w,h)|{
            let path=dir.join(name(id,v));
            file_write(&path,&encoded).map_err(|_|ApiError::internal())?;
            if v==Variant::Full {dimensions=(w as i32,h as i32);}
            created.push(path);
            Ok(())
        });
        if let Err(e)=result {
            for path in created { let _=std::fs::remove_file(path); }
            return Err(e);
        }
    }
    Ok(dimensions)
}
// A subprocess never sees the uploaded filename, metadata, or user-supplied arguments.
// Bound runtime and output; stderr is discarded to avoid exposing private media metadata.
fn run_tool(mut command:Command,stdout:Stdio,timeout:Duration)->Result<()> {
    let mut child=command.env_clear().env("PATH","/usr/bin:/bin").stdin(Stdio::null()).stdout(stdout).stderr(Stdio::null()).spawn().map_err(|_|ApiError::internal())?;
    let deadline=Instant::now()+timeout;
    loop {
        match child.try_wait(){
            Ok(Some(s))=>return if s.success(){Ok(())}else{Err(ApiError::bad("Video could not be decoded"))},
            Ok(None) if Instant::now()<deadline=>std::thread::sleep(Duration::from_millis(40)),
            _=>{let _=child.kill();let _=child.wait();return Err(ApiError::bad("Video processing limit exceeded"));}
        }
    }
}
fn probe_info(dir:&FsPath,input:&FsPath,format:&str,recording:bool)->Result<(i32,i32,Option<i32>)>{
    let output=dir.join(format!("probe-{}.json",Uuid::new_v4()));
    let file=std::fs::OpenOptions::new().write(true).create_new(true).open(&output).map_err(|_|ApiError::internal())?;
    let mut c=Command::new("ffprobe");
    c.args(["-v","error","-max_alloc","67108864","-protocol_whitelist","file","-format_whitelist",format,
        "-probesize","8388608","-analyzeduration","5000000","-show_entries",
        "format=duration:stream=codec_type,codec_name,width,height,avg_frame_rate","-of","json","-i"]).arg(input);
    run_tool(c,Stdio::from(file),Duration::from_secs(10))?;
    if std::fs::metadata(&output).map_err(|_|ApiError::internal())?.len()>64*1024{return Err(ApiError::bad("Video contains too many streams"));}
    let v:Value=serde_json::from_slice(&std::fs::read(output).map_err(|_|ApiError::internal())?).map_err(|_|ApiError::bad("Invalid video"))?;
    // Streaming MediaRecorder WebM/fragmented MP4 may not write duration
    // until normalization. Keep all other probe limits, then enforce the
    // exact note duration on the bounded, normalized MP4 before publication.
    let duration=v["format"]["duration"].as_str().and_then(|v|v.parse::<f64>().ok());
    if let Some(duration)=duration{
        if !duration.is_finite()||duration<=0.0||duration>if recording {60.0}else{MAX_VIDEO_DURATION}{
            return Err(ApiError::bad(if recording {"Video note must be at most 60 seconds"}else{"Video duration must be between 0 and 120 seconds"}));
        }
    }else if !recording{return Err(ApiError::bad("Video duration must be between 0 and 120 seconds"));}

    let streams=v["streams"].as_array().ok_or(ApiError::bad("Invalid video streams"))?;
    if streams.len()>2{return Err(ApiError::bad("Only one video and optional audio stream supported"));}
    let video:Vec<_>=streams.iter().filter(|s|s["codec_type"]=="video").collect();
    if video.len()!=1||streams.iter().filter(|s|s["codec_type"]=="audio").count()>1||streams.iter().any(|s|s["codec_type"]!="video" && s["codec_type"]!="audio"){
        return Err(ApiError::bad("Only one video and optional audio stream supported"));
    }
    let stream=video[0];
    let w=stream["width"].as_i64().unwrap_or(0);
    let h=stream["height"].as_i64().unwrap_or(0);
    if !(2..=1920).contains(&w)||!(2..=1920).contains(&h)||w*h>1920*1080{return Err(ApiError::bad("Video exceeds Full HD pixel limit"));}
    let fps=stream["avg_frame_rate"].as_str().and_then(|r|r.split_once('/')).and_then(|(a,b)|Some(a.parse::<f64>().ok()?/b.parse::<f64>().ok()?)).unwrap_or(0.0);
    if fps>60.0||(!recording&&(!fps.is_finite()||fps<=0.0)){return Err(ApiError::bad("Video frame rate must be between 1 and 60 fps"));}
    Ok((w as i32,h as i32,duration.map(|v|(v*1000.0).ceil() as i32)))
}
fn probe(dir:&FsPath,input:&FsPath,format:&str)->Result<(i32,i32,i32)>{
    let (w,h,d)=probe_info(dir,input,format,false)?;
    Ok((w,h,d.ok_or(ApiError::bad("Missing normalized video duration"))?))
}
fn ffmpeg_input(input:&FsPath,format:&str)->Command {
    let mut c=Command::new("ffmpeg");
    c.args(["-nostdin","-hide_banner","-loglevel","error","-xerror","-n","-max_alloc","67108864","-max_pixels","2073600",
        "-protocol_whitelist","file","-format_whitelist",format,"-threads","1","-i"]).arg(input);
    c
}
fn persist_video(dir:&FsPath,id:Uuid,input:&FsPath,format:&str,note:bool)->Result<MediaInfo>{
    let (_,_,input_duration)=probe_info(dir,input,format,note)?;
    let output=dir.join(name(id,Variant::Video));
    let mut c=ffmpeg_input(input,format);
    // Always normalize; clean container+elementary stream, omit non-A/V streams, tags, chapters and locations.
    let filter=if note{"crop='trunc(min(iw,ih)/2)*2':'trunc(min(iw,ih)/2)*2',scale='min(720,iw)':'min(720,ih)',setsar=1"}else{"scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1"};
    c.args(["-map","0:v:0","-map","0:a:0?","-map_metadata","-1","-map_chapters","-1",
        "-vf",filter,"-filter_threads","1","-threads","2",
        "-c:v","libx264","-preset","veryfast","-crf","23","-pix_fmt","yuv420p","-r","30",
        "-c:a","aac","-ac","2","-b:a","96k","-t",if note{"61"}else{"120"},"-fs",if note{"33554432"}else{"67108864"},"-movflags","+faststart","-f","mp4"]).arg(&output);
    run_tool(c,Stdio::null(),Duration::from_secs(180))?;
    let (width,height,duration)=probe(dir,&output,"mov,mp4,m4a,3gp,3g2,mj2")?;
    if input_duration.is_some_and(|input_duration|(duration-input_duration).abs()>1000)||
        (note&&(duration>MAX_NOTE_DURATION_MS||width!=height)){return Err(ApiError::bad("Encoded video exceeded processing limits"));}
    let len=std::fs::metadata(&output).map_err(|_|ApiError::internal())?.len();
    if len==0||len>if note{MAX_NOTE_UPLOAD as u64}else{MAX_UPLOAD as u64}{return Err(ApiError::bad("Encoded video exceeds size limit"));}
    let poster=dir.join("poster.jpg");
    let mut c=ffmpeg_input(&output,"mov,mp4,m4a,3gp,3g2,mj2");
    c.args(["-map","0:v:0","-frames:v","1","-an","-map_metadata","-1","-q:v","3","-threads","1","-f","image2","-update","1"]).arg(&poster);
    run_tool(c,Stdio::null(),Duration::from_secs(15))?;
    // Re-encode poster through the same metadata-free photo path.
    let bytes=std::fs::read(&poster).map_err(|_|ApiError::internal())?;
    let img=decode_photo(&bytes)?;
    for (v,side,quality) in [(Variant::Preview,1280,84),(Variant::Thumb,400,80)] {
        let (encoded,_,_)=encode_jpg(&img,side,quality)?;
        file_write(&dir.join(name(id,v)),&encoded).map_err(|_|ApiError::internal())?;
    }
    Ok(MediaInfo{width,height,duration_ms:Some(duration)})
}
fn prepare_media(dir:&FsPath,id:Uuid,size:u64,note:bool)->Result<MediaInfo>{
    use std::io::Read;
    let input=dir.join("input");
    let mut file=std::fs::File::open(&input).map_err(|_|ApiError::internal())?;
    let mut header=[0u8;12]; let n=file.read(&mut header).map_err(|_|ApiError::internal())?;
    // ISO base-media files and EBML WebM only; force demuxer whitelist and local protocol.
    if n>=8 && &header[4..8]==b"ftyp"{return persist_video(dir,id,&input,"mov,mp4,m4a,3gp,3g2,mj2",note);}
    if n>=4 && header[..4]==[0x1a,0x45,0xdf,0xa3]{return persist_video(dir,id,&input,"matroska,webm",note);}
    if note{return Err(ApiError::bad("A video note requires MP4 or WebM video"));}
    if size>MAX_PHOTO_UPLOAD as u64{return Err(ApiError(StatusCode::PAYLOAD_TOO_LARGE,"Image exceeds upload size limit"));}
    let bytes=std::fs::read(input).map_err(|_|ApiError::internal())?;
    let (width,height)=persist_photo(dir,id,&bytes)?;
    Ok(MediaInfo{width,height,duration_ms:None})
}
pub(crate) async fn upload(State(s):State<AppState>,headers:HeaderMap,multipart:Multipart)->Result<(StatusCode,Json<Value>)>{
    let owner=auth::require_user(&s,&headers).await?;
    upload_for(s,owner,None,multipart).await
}
pub(crate) async fn upload_video_note(State(s):State<AppState>,headers:HeaderMap,Path(cid):Path<i64>,multipart:Multipart)->Result<(StatusCode,Json<Value>)>{
    let owner=auth::require_user(&s,&headers).await?;
    if !(1..=9_007_199_254_740_991).contains(&cid){return Err(ApiError::bad("Invalid conversation ID"));}
    let authorized=sqlx::query_scalar::<_,bool>("SELECT EXISTS(SELECT 1 FROM instamaps_v3.conversations c JOIN instamaps_v3.users peer ON peer.id=CASE WHEN c.user_low=$2 THEN c.user_high ELSE c.user_low END AND peer.is_active WHERE c.id=$1 AND $2 IN(c.user_low,c.user_high))")
        .bind(cid).bind(owner).fetch_one(&s.db).await?;
    if !authorized{return Err(ApiError::missing());}
    upload_for(s,owner,Some(cid),multipart).await
}
async fn upload_for(s:AppState,owner:i64,chat:Option<i64>,mut multipart:Multipart)->Result<(StatusCode,Json<Value>)>{
    let note=chat.is_some();
    let permit=s.media_slots.clone().try_acquire_owned().map_err(|_|ApiError::busy())?;
    let temp=TempUpload::create()?;
    let mut size=None;
    while let Some(mut field)=multipart.next_field().await.map_err(|_|ApiError::bad("Invalid multipart upload"))? {
        if field.name()!=Some("file"){continue;}
        if size.is_some(){return Err(ApiError::bad("Only one file per upload"));}
        let mut file=tokio::fs::OpenOptions::new().write(true).create_new(true).open(temp.0.join("input")).await.map_err(|_|ApiError::internal())?;
        let mut total=0u64;
        while let Some(chunk)=field.chunk().await.map_err(|_|ApiError::bad("Invalid multipart data"))? {
            total=total.saturating_add(chunk.len() as u64);
            if total>if note{MAX_NOTE_UPLOAD as u64}else{MAX_UPLOAD as u64}{return Err(ApiError(StatusCode::PAYLOAD_TOO_LARGE,"Media exceeds upload size limit"));}
            file.write_all(&chunk).await.map_err(|_|ApiError::internal())?;
        }
        file.flush().await.map_err(|_|ApiError::internal())?;
        size=Some(total);
    }
    let size=size.ok_or(ApiError::bad("Multipart field 'file' required"))?;
    let id=Uuid::new_v4();
    let (temp,info,_permit)=tokio::task::spawn_blocking(move||{
        let info=prepare_media(&temp.0,id,size,note)?;
        Ok::<_,ApiError>((temp,info,permit))
    }).await.map_err(|_|ApiError::internal())??;
    let store=s.storage.default_id().to_string();
    let relative=name(id,info.full());
    let keys=[relative.clone(),name(id,Variant::Preview),name(id,Variant::Thumb)];
    for key in &keys {
        if let Err(error)=s.storage.put_file(&store,key,&temp.0.join(key)).await{
            // StorageError has only fixed labels, not raw provider/IO errors.
            tracing::warn!(target:"instamaps_api::storage",storage_operation="publish_media",storage_error_class=?error,"Media upload storage unavailable");
            for cleanup in &keys{let _=s.storage.delete(&store,cleanup).await;}
            return Err(ApiError(StatusCode::SERVICE_UNAVAILABLE,"Media storage unavailable"));
        }
    }
    // Files are unreachable until database commit. Insert ownership and event in one transaction.
    let prepared:Result<_> = async {
        let mut tx=s.db.begin().await?;
        sqlx::query("INSERT INTO instamaps_v3.media(id,owner_id,relative_path,width,height,storage_id,kind,mime_type,duration_ms,chat_conversation_id) VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)")
            .bind(id).bind(owner).bind(&relative).bind(info.width).bind(info.height).bind(&store).bind(info.kind()).bind(info.mime()).bind(info.duration_ms).bind(chat).execute(&mut *tx).await?;
        // Private communication never enters the public-media analysis pipeline.
        if !note{enqueue(&mut tx,"media.uploaded",json!({"media_id":id,"relative_path":relative,"storage_id":store,"kind":info.kind()})).await?;}
        Ok(tx)
    }.await;
    let tx=match prepared{Ok(tx)=>tx,Err(e)=>{
        for key in &keys{let _=s.storage.delete(&store,key).await;}
        return Err(e);
    }};
    // An ambiguous commit error can mean the server committed successfully.
    tx.commit().await?;
    Ok((StatusCode::CREATED,Json(info.response(id))))
}
// Single RFC byte range; reject multi-range and malformed/unsatisfiable values.
fn byte_range(raw:&str,len:u64)->Option<(u64,u64)>{
    if len==0{return None;}
    let (a,b)=raw.strip_prefix("bytes=")?.split_once('-')?;
    if !a.bytes().all(|c|c.is_ascii_digit())||!b.bytes().all(|c|c.is_ascii_digit()){return None;}
    if a.is_empty(){let n=b.parse::<u64>().ok()?;if n==0{return None;}return Some((len.saturating_sub(n),len));}
    let start=a.parse::<u64>().ok()?;
    let end=if b.is_empty(){len}else{b.parse::<u64>().ok()?.saturating_add(1).min(len)};
    if start>=len||start>=end{return None;}Some((start,end))
}
pub(crate) async fn serve(State(s):State<AppState>,headers:HeaderMap,Path(filename):Path<String>)->Result<Response>{
    let (id,variant)=parse_filename(&filename).ok_or_else(ApiError::missing)?;
    let viewer=auth::viewer(&s,&headers).await?.unwrap_or(0);
    let row=sqlx::query_as::<_,(String,String)>(
        "SELECT m.storage_id,m.kind FROM instamaps_v3.media m JOIN instamaps_v3.users u ON u.id=m.owner_id AND u.is_active
           WHERE m.id=$1 AND (
             (m.chat_conversation_id IS NULL AND (m.owner_id=$2 OR ($3 AND m.kind='image' AND u.avatar_url=('/media/' || m.id || '-thumb.jpg'))
             OR EXISTS(SELECT 1 FROM instamaps_v3.post_images pi JOIN instamaps_v3.posts p ON p.id=pi.post_id
                JOIN instamaps_v3.users pu ON pu.id=p.author_id AND pu.is_active
                WHERE pi.media_id=m.id AND p.status='published')))
             OR (m.chat_conversation_id IS NOT NULL AND EXISTS(SELECT 1 FROM instamaps_v3.conversations c
                WHERE c.id=m.chat_conversation_id AND $2 IN(c.user_low,c.user_high)
                  AND (EXISTS(SELECT 1 FROM instamaps_v3.messages msg WHERE msg.video_note_id=m.id
                       AND msg.conversation_id=c.id AND msg.sender_id=m.owner_id AND msg.deleted_at IS NULL)
                    OR (m.owner_id=$2 AND NOT EXISTS(SELECT 1 FROM instamaps_v3.messages msg WHERE msg.video_note_id=m.id))))))")
        .bind(id).bind(viewer).bind(variant==Variant::Thumb).fetch_optional(&s.db).await?.ok_or_else(ApiError::missing)?;
    let (store,kind)=row;
    if (variant==Variant::Video && kind!="video")||(variant==Variant::Full&&kind!="image"){return Err(ApiError::missing());}
    let key=name(id,variant);
    let storage_error=|e:crate::storage::StorageError| if e.is_not_found(){ApiError::missing()}else{ApiError(StatusCode::SERVICE_UNAVAILABLE,"Media storage unavailable")};
    let len=s.storage.head_len(&store,&key).await.map_err(storage_error)?;
    if len==0 || len>MAX_UPLOAD as u64{return Err(ApiError::missing());}
    let range=if variant==Variant::Video {headers.get(header::RANGE)}else{None};
    let (status,start,end)=match range {
        None=>(StatusCode::OK,0,len),
        Some(value)=>match value.to_str().ok().and_then(|v|byte_range(v,len)){
            Some((start,end))=>(StatusCode::PARTIAL_CONTENT,start,end),
            None=>return Ok((StatusCode::RANGE_NOT_SATISFIABLE,[(header::CONTENT_RANGE,format!("bytes */{len}")),
                (header::CACHE_CONTROL,"private, no-store".to_string())]).into_response())
        }
    };
    // Stream at most 1 MiB per storage read, apply natural socket backpressure; no full-video allocation.
    let first_end=start.saturating_add(1024*1024).min(end);
    let first=s.storage.get_range(&store,&key,start,first_end).await.map_err(storage_error)?;
    let (reader,mut writer)=tokio::io::duplex(128*1024);
    let storage=s.storage.clone();
    tokio::spawn(async move{
        if writer.write_all(&first).await.is_err(){return;}
        let mut cursor=first_end;
        while cursor<end{
            let next=cursor.saturating_add(1024*1024).min(end);
            match storage.get_range(&store,&key,cursor,next).await {
                Ok(bytes) if bytes.len() as u64==next-cursor=>{
                    if writer.write_all(&bytes).await.is_err(){break;}
                    cursor=next;
                },
                _=>break,
            }
        }
        let _=writer.shutdown().await;
    });
    let body=Body::from_stream(tokio_util::io::ReaderStream::new(reader));
    let mut response=(status,[(header::CONTENT_TYPE,if variant==Variant::Video{"video/mp4"}else{"image/jpeg"}.to_string()),
        (header::CACHE_CONTROL,"private, no-store".to_string()),(header::CONTENT_LENGTH,(end-start).to_string())],body).into_response();
    if variant==Variant::Video{
        use axum::http::HeaderValue;
        response.headers_mut().insert(header::ACCEPT_RANGES,HeaderValue::from_static("bytes"));
        if status==StatusCode::PARTIAL_CONTENT{
            response.headers_mut().insert(header::CONTENT_RANGE,HeaderValue::from_str(&format!("bytes {start}-{}/{len}",end-1)).map_err(|_|ApiError::internal())?);
        }
    }
    Ok(response)
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn canonical_names_only(){
        let id=Uuid::new_v4();
        assert_eq!(parse_filename(&name(id,Variant::Thumb)),Some((id,Variant::Thumb)));
        assert!(parse_filename(&format!("../{id}.jpg")).is_none());
        assert!(parse_filename(&format!("{id}.png")).is_none());
        assert!(parse_filename("secret.env").is_none());
        assert!(parse_filename(&format!("{id}-raw.upload")).is_none());
    }
    #[test]fn video_ranges(){
        assert_eq!(byte_range("bytes=0-9",100),Some((0,10)));
        assert_eq!(byte_range("bytes=95-120",100),Some((95,100)));
        assert_eq!(byte_range("bytes=-10",100),Some((90,100)));
        assert_eq!(byte_range("bytes=20-",100),Some((20,100)));
        for raw in ["bytes=100-","bytes=5-3","bytes=-0","bytes=0-1,4-7","items=0-1"]{assert_eq!(byte_range(raw,100),None);}
    }
    #[test]fn image_roundtrip(){
        let img=DynamicImage::new_rgb8(32,16);
        let (bytes,w,h)=encode_jpg(&img,400,80).unwrap();
        assert_eq!((w,h),(32,16));
        assert_eq!(decode_photo(&bytes).unwrap().dimensions(),(32,16));
        assert!(decode_photo(b"not an image").is_err());
    }
}

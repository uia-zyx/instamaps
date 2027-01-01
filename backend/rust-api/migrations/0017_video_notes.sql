-- A video note is a private conversation attachment, never public post media.
ALTER TABLE instamaps_v3.media
 ADD COLUMN chat_conversation_id bigint REFERENCES instamaps_v3.conversations(id) ON DELETE CASCADE,
 ADD CONSTRAINT chat_video_media CHECK(chat_conversation_id IS NULL OR
   (kind='video' AND duration_ms BETWEEN 1 AND 60000 AND width=height));
CREATE INDEX media_chat_conversation ON instamaps_v3.media(chat_conversation_id) WHERE chat_conversation_id IS NOT NULL;

ALTER TABLE instamaps_v3.messages
 ADD COLUMN video_note_id uuid UNIQUE REFERENCES instamaps_v3.media(id) DEFERRABLE INITIALLY DEFERRED,
 DROP CONSTRAINT messages_body,
 ADD CONSTRAINT messages_body CHECK(
   (deleted_at IS NULL AND body IS NOT NULL AND char_length(body)<=4000
       AND (char_length(body)>=1 OR video_note_id IS NOT NULL))
   OR (deleted_at IS NOT NULL AND body IS NULL)
 );

CREATE FUNCTION instamaps_v3.assert_chat_media_scope()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='UPDATE' AND NEW.chat_conversation_id IS DISTINCT FROM OLD.chat_conversation_id THEN
        RAISE EXCEPTION 'media conversation scope is immutable' USING ERRCODE='23514';
    END IF;
    IF NEW.chat_conversation_id IS NOT NULL AND NOT EXISTS(
        SELECT 1 FROM instamaps_v3.conversations c WHERE c.id=NEW.chat_conversation_id AND NEW.owner_id IN(c.user_low,c.user_high)
    ) THEN RAISE EXCEPTION 'chat media owner is not a participant' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER media_chat_scope BEFORE INSERT OR UPDATE OF chat_conversation_id,owner_id ON instamaps_v3.media
FOR EACH ROW EXECUTE FUNCTION instamaps_v3.assert_chat_media_scope();

CREATE FUNCTION instamaps_v3.assert_note_attachment()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='UPDATE' AND NEW.video_note_id IS DISTINCT FROM OLD.video_note_id THEN
        RAISE EXCEPTION 'message attachment is immutable' USING ERRCODE='23514';
    END IF;
    IF NEW.video_note_id IS NOT NULL AND NOT EXISTS(
        SELECT 1 FROM instamaps_v3.media m WHERE m.id=NEW.video_note_id AND m.owner_id=NEW.sender_id AND m.chat_conversation_id=NEW.conversation_id AND m.kind='video'
    ) THEN RAISE EXCEPTION 'invalid video note attachment' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER message_video_note_owner BEFORE INSERT OR UPDATE OF video_note_id,conversation_id,sender_id ON instamaps_v3.messages
FOR EACH ROW EXECUTE FUNCTION instamaps_v3.assert_note_attachment();

CREATE FUNCTION instamaps_v3.prevent_private_post_media()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS(SELECT 1 FROM instamaps_v3.media m WHERE m.id=NEW.media_id AND m.chat_conversation_id IS NOT NULL)
    THEN RAISE EXCEPTION 'private chat media cannot be attached to a public post' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER post_images_chat_guard BEFORE INSERT OR UPDATE OF media_id ON instamaps_v3.post_images
FOR EACH ROW EXECUTE FUNCTION instamaps_v3.prevent_private_post_media();

CREATE OR REPLACE FUNCTION instamaps_v3.message_json(m instamaps_v3.messages)
RETURNS jsonb LANGUAGE sql STABLE PARALLEL SAFE AS $$
    SELECT jsonb_build_object(
        'id',m.id,'conversation_id',m.conversation_id,'sender_id',m.sender_id,
        'body',coalesce(m.body,''),'client_id',m.client_id,'created_at',m.created_at,
        'edited_at',m.edited_at,'deleted_at',m.deleted_at,'reply_to_id',m.reply_to_id,
        'reactions',CASE WHEN m.deleted_at IS NOT NULL THEN '[]'::jsonb ELSE
            coalesce((SELECT jsonb_agg(jsonb_build_object('emoji',r.emoji,'user_id',r.user_id) ORDER BY r.user_id)
                FROM instamaps_v3.message_reactions r
                JOIN instamaps_v3.conversations c ON c.id=r.conversation_id
                WHERE r.conversation_id=m.conversation_id AND r.message_id=m.id
                  AND r.user_id IN (c.user_low,c.user_high)), '[]'::jsonb) END,
        'video_note',CASE WHEN m.deleted_at IS NOT NULL THEN NULL ELSE
            (SELECT jsonb_build_object('id',v.id,'kind',v.kind,'mime_type',v.mime_type,
                'width',v.width,'height',v.height,'duration_ms',v.duration_ms,
                'full_url','/media/'||v.relative_path,'video_url','/media/'||v.relative_path,
                'preview_url','/media/'||v.id||'-preview.jpg','thumb_url','/media/'||v.id||'-thumb.jpg')
                FROM instamaps_v3.media v WHERE v.id=m.video_note_id AND v.owner_id=m.sender_id
                  AND v.chat_conversation_id=m.conversation_id AND v.kind='video')
            END
    )
$$;

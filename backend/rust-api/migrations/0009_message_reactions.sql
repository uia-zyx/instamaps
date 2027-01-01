-- Private one-to-one reactions; at most one reaction per actual participant.
CREATE TABLE instamaps_v3.message_reactions (
    conversation_id bigint NOT NULL,
    message_id bigint NOT NULL,
    user_id bigint NOT NULL REFERENCES instamaps_v3.users(id) ON DELETE CASCADE,
    emoji text NOT NULL CHECK(emoji IN ('👍','❤️','😂','😮','😢','🔥')),
    PRIMARY KEY (message_id,user_id),
    FOREIGN KEY (conversation_id,message_id)
        REFERENCES instamaps_v3.messages(conversation_id,id) ON DELETE CASCADE
);

CREATE FUNCTION instamaps_v3.assert_reaction_participant()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    -- Lock the parent rows while validating, preventing a concurrent soft deletion.
    PERFORM 1 FROM instamaps_v3.conversations c
      JOIN instamaps_v3.messages m ON m.conversation_id=c.id
      WHERE c.id=NEW.conversation_id AND m.id=NEW.message_id
        AND m.deleted_at IS NULL AND NEW.user_id IN (c.user_low,c.user_high)
      FOR SHARE OF c,m;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'reaction requires a live message and participant' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER instamaps_v3_reaction_participant
BEFORE INSERT OR UPDATE ON instamaps_v3.message_reactions
FOR EACH ROW EXECUTE FUNCTION instamaps_v3.assert_reaction_participant();

CREATE FUNCTION instamaps_v3.clear_deleted_message_reactions()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.deleted_at IS NOT NULL AND OLD.deleted_at IS NULL THEN
        DELETE FROM instamaps_v3.message_reactions WHERE message_id=NEW.id;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER instamaps_v3_reaction_deleted_message
AFTER UPDATE OF deleted_at ON instamaps_v3.messages
FOR EACH ROW EXECUTE FUNCTION instamaps_v3.clear_deleted_message_reactions();

-- All current callers authorize the conversation before using this read model.
-- Defensive participant filtering also avoids returning any stale direct-SQL data.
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
                  AND r.user_id IN (c.user_low,c.user_high)), '[]'::jsonb) END
    )
$$;

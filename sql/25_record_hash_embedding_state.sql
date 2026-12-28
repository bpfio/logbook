-- 25: 为批量写入提供稳定内容哈希与向量状态
--
-- record_hash 用于跳过完全相同的重复写入。
-- embedding_text_hash 绑定当前向量对应的嵌入输入，正文变化后可使旧向量失效。

ALTER TABLE shared.records
    ADD COLUMN IF NOT EXISTS record_hash TEXT,
    ADD COLUMN IF NOT EXISTS embedding_text_hash TEXT,
    ADD COLUMN IF NOT EXISTS embedding_status VARCHAR(16) NOT NULL DEFAULT 'pending';

-- 存量有向量的数据只能确认状态为 ready，不能伪造其文本哈希。首次写入时自动补齐。
UPDATE shared.records
SET embedding_status = 'ready'
WHERE embedding IS NOT NULL
  AND embedding_status = 'pending';

CREATE INDEX IF NOT EXISTS idx_records_embedding_pending
    ON shared.records (project_id, dataset_code, id)
    WHERE embedding IS NULL;

CREATE INDEX IF NOT EXISTS idx_records_record_hash
    ON shared.records (project_id, dataset_code, record_hash)
    WHERE record_hash IS NOT NULL;

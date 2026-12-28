-- 25: 为批量写入提供稳定内容哈希与向量状态
--
-- record_hash 用于跳过完全相同的重复写入。
-- embedding_text_hash 绑定当前向量对应的嵌入输入，正文变化后可使旧向量失效。

ALTER TABLE shared.records
    ADD COLUMN IF NOT EXISTS record_hash TEXT,
    ADD COLUMN IF NOT EXISTS embedding_text_hash TEXT,
    ADD COLUMN IF NOT EXISTS embedding_status VARCHAR(16) NOT NULL DEFAULT 'pending';

-- 不回填 embedding_status。存量向量文本哈希未知，写入路径会依据 embedding 是否存在和
-- 当前正文哈希即时判断向量是否有效，并在首次更新时补齐状态；避免迁移期间重写全表。

CREATE INDEX IF NOT EXISTS idx_records_embedding_pending
    ON shared.records (project_id, dataset_code, id)
    WHERE embedding IS NULL;

CREATE INDEX IF NOT EXISTS idx_records_record_hash
    ON shared.records (project_id, dataset_code, record_hash)
    WHERE record_hash IS NOT NULL;

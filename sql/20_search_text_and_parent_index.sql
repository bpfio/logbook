-- ============================================================================
-- 20: 检索加速
--   1. search_text 生成列: 文号 + 机关 + payload 全文拼接, 供关键词子串召回;
--      原先每行现算 payload::text, 16k 行实测 750ms, 落列后只需顺序扫描。
--   2. payload->>'parent_doc_no' 表达式索引: 文号精确通道按父单号等值匹配,
--      原先全表扫 JSONB (293ms)。
-- ============================================================================

BEGIN;

ALTER TABLE shared.records
    ADD COLUMN IF NOT EXISTS search_text text
    GENERATED ALWAYS AS (
        (doc_no)::text || ' ' || COALESCE(entity_name::text, '') || ' ' || COALESCE(payload::text, '')
    ) STORED;

CREATE INDEX IF NOT EXISTS idx_records_parent_docno
    ON shared.records ((payload->>'parent_doc_no'))
    WHERE payload ? 'parent_doc_no';

COMMIT;

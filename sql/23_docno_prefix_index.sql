-- 23_docno_prefix_index.sql
-- 文号前缀检索 (doc_no LIKE '父单号#%') 专用索引。
--
-- 背景: idx_records_doc (project_id, doc_no) 使用默认排序规则, LIKE 前缀无法命中;
-- 旧 SQL 把 starts_with 写进相关子查询, 每行执行一次, 生产 23,506 行实测
-- Seq Scan 733ms (SubPlan rows=16330)。text_pattern_ops 让 btree 支持
-- LIKE 'prefix%', 与 project_id 组合后可直接定位到父单号下的切片。
CREATE INDEX IF NOT EXISTS idx_records_doc_pattern
    ON shared.records (project_id, doc_no text_pattern_ops);

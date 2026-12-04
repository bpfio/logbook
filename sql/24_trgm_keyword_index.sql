-- 24_trgm_keyword_index.sql
-- 中文多关键词检索: pg_trgm 三元组表达式索引 (0.9.3)。
--
-- 背景: Postgres 'simple' 分词不切中文, 整句是一个 lexeme, idx_records_tsv 对
-- "小微企业 增值税 免税" 这类空格分隔查询基本零命中; 全库子串扫描在生产实测
-- 3 词 5.8 秒 (23510 行 / 19MB 正文, 128MB 缓存装不下), 只能靠多通道向量兜底。
--
-- 正文实际落在 payload->>'text' (16330 条切片, 9.4MB) 与 payload->>'body'
-- (5055 条父法规, 9.4MB), 其余 payload 键合计不足 0.2MB, 故索引表达式只拼这两列。
-- 表达式必须与 src/logbook/db.py 中 TRGM_TEXT_EXPR 逐字一致, 否则规划器不会用该索引。
--
-- pg_trgm 要求 LIKE 模式至少 3 个字符才能抽取三元组, 因此检索侧只把 >=3 字的关键词
-- 送进本通道 (2 字词由向量/全文通道覆盖), 详见 db.trgm_tokens()。
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE INDEX IF NOT EXISTS idx_records_text_trgm
    ON shared.records USING GIN (
        (coalesce(payload->>'text', '') || ' ' || coalesce(payload->>'body', '')) gin_trgm_ops
    );

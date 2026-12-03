-- ============================================================================
-- Logbook 0.8.9: 冻结权限参数面 (20_freeze_acl_mode.sql)
--
-- 背景 (2026-12-03 实测):
--   生产 project_groups / principal_groups / groups 三张表恒为空,
--   即 acl_project_visible() 的 "NOT EXISTS(project_groups)" 分支永远为真。
--   但 RLS 仍为每一行调用该函数 (内含 3 个子查询), 规划器因此放弃
--   idx_records_tsv 改走作用域索引/全扫:
--     无 RLS: Bitmap Index Scan on idx_records_tsv   47ms (16,330 行)
--     有 RLS: Seq Scan + per-row 函数               970ms 热 / 13s 冷
--
-- 方案: 可见性收敛为二值状态
--   open        无任何项目挂组 —— 数据面不降权, RLS 不参与 (与未启用 ACL 等价)
--   restricted  存在项目挂组   —— 保留原有函数语义, 逐行判定
--   本迁移只给 SELECT 策略加一条 "开放态短路", 不删除 acl_project_visible 定义,
--   受限态语义与 19 号迁移完全一致, 可无损回滚 (重跑 19 号迁移即可)。
--
-- 幂等执行。
-- ============================================================================

DROP POLICY IF EXISTS p_records_select ON shared.records;

CREATE POLICY p_records_select ON shared.records
    FOR SELECT
    USING (
        -- 开放态短路: 由 db._init_data_conn 在无挂组时写入连接级 GUC。
        -- 该分支为常量判定, 不引用表列, 不会把检索挤离 GIN 索引。
        current_setting('logbook.acl_mode', true) = 'open'
        OR shared.acl_project_visible((project_id)::text)
        OR (
            (dataset_code)::text = 'sys_devlog'
            AND (payload ->> 'visibility') = 'public_safe'
        )
    );

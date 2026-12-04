-- ============================================================================
-- Logbook 0.9.0: 历史表归档 (22_archive_legacy.sql)
--
-- 背景: 0.6.0 起旧表统一重命名为 _legacy_* 物理封存, 应用代码已无任何引用
--       (`rg '_legacy_' src/ scripts/` 为空)。它们留在 shared 与各项目 schema 里,
--       只增加认知负担。
--
-- 动作: 移动到同名的 archive_<schema> 归档区 (保持表名不变)。
--       分 schema 归档是为了避免 pkey/index 约束名跨 schema 冲突。
--       数据零删除, 需要时 `ALTER TABLE archive_x.t SET SCHEMA x` 即可回迁。
--       已验证 _legacy_* 无任何视图/外键依赖 (pg_depend 查询为空)。
--
-- 探针数据: probe 项目下的 probe_ds / probe_f5_verify 为 2026-10~11 测试残留,
--           标记为 cancelled (检索默认排除), 不物理删除。
--
-- 幂等执行。
-- ============================================================================

DO $$
DECLARE
    r record;
    archive_schema text;
BEGIN
    -- 归档区按来源 schema 划分: brix._legacy_tasks -> archive_brix._legacy_tasks
    FOR r IN
        SELECT DISTINCT schemaname FROM pg_tables WHERE tablename LIKE '_legacy_%'
    LOOP
        EXECUTE format('CREATE SCHEMA IF NOT EXISTS %I', 'archive_' || r.schemaname);
    END LOOP;

    FOR r IN
        SELECT schemaname, tablename
        FROM pg_tables
        WHERE tablename LIKE '_legacy_%'
          AND schemaname NOT LIKE 'archive\_%'
        ORDER BY schemaname, tablename
    LOOP
        archive_schema := 'archive_' || r.schemaname;
        IF to_regclass(format('%I.%I', archive_schema, r.tablename)) IS NOT NULL THEN
            RAISE NOTICE 'skip (already archived): %.%', archive_schema, r.tablename;
            CONTINUE;
        END IF;
        EXECUTE format('ALTER TABLE %I.%I SET SCHEMA %I', r.schemaname, r.tablename, archive_schema);
    END LOOP;
END $$;

-- 探针残留: 标记取消 (search 默认排除 cancelled), 保留原始行以便追溯
UPDATE shared.records
SET status = 'cancelled',
    updated_at = CURRENT_TIMESTAMP
WHERE project_id = 'probe'
  AND dataset_code IN ('probe_ds', 'probe_f5_verify')
  AND status <> 'cancelled';

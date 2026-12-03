-- ============================================================================
-- 19: 落地 public_safe 手记的全局可见语义
--    - 读: 项目成员可见全部; 任意已认证身份可读 public_safe 手记
--    - 写: 仍严格限制在项目成员内 (INSERT/UPDATE/DELETE 策略不变)
-- ============================================================================

BEGIN;

DO $$
BEGIN
    IF to_regclass('shared.records') IS NOT NULL
       AND EXISTS (
           SELECT 1 FROM pg_proc p
           JOIN pg_namespace n ON n.oid = p.pronamespace
           WHERE n.nspname = 'shared' AND p.proname = 'acl_project_visible'
       )
    THEN
        DROP POLICY IF EXISTS p_records_select ON shared.records;
        CREATE POLICY p_records_select ON shared.records
            FOR SELECT
            USING (
                shared.acl_project_visible(project_id)
                OR (dataset_code = 'sys_devlog' AND payload->>'visibility' = 'public_safe')
            );
    END IF;
END $$;

COMMIT;

-- ============================================================================
-- Logbook 0.9.0: 单用户模式 (21_single_user_mode.sql)
--
-- 目标: 单用户 / 极简 / 高可靠。
-- 多用户 ACL 在 0.8.9 已被冻结 (生产 groups/project_groups/principal_groups 恒为空),
-- 其 RLS 与角色降权只剩成本:
--   1. 逐行可见性函数把全文检索挤出 GIN 索引 (16,330 行 47ms -> 970ms 热 / 13s 冷);
--   2. 每条连接 SET ROLE + 会话 GUC 断言, 换池/模式切换都是故障面;
--   3. 账户角色/组成员同步是启动期额外 DDL。
--
-- 本迁移只关闭行级安全, 不删除:
--   - 表 (projects / principals / groups / project_groups / principal_groups)
--   - 数据 (全部保留)
--   - 策略定义 (保留, 便于需要时重新 ENABLE)
--
-- 回滚: 依次重跑 09 / 10 / 13 号迁移中的 ENABLE ROW LEVEL SECURITY 语句,
--       或执行文件末尾注释中的三条 ALTER TABLE ... ENABLE ROW LEVEL SECURITY。
--
-- 幂等执行。
-- ============================================================================

-- 注意: devlogs / researches 在 0.6.0 已转为兼容视图, 视图不支持 RLS 开关,
-- 故按 relkind='r' (普通表) 守卫, 幂等且可重复执行。
DO $$
DECLARE
    target text;
BEGIN
    FOREACH target IN ARRAY ARRAY[
        'shared.records',
        'shared.projects',
        'shared.devlogs',
        'shared.researches',
        'shared.file_leases',
        'shared.agent_messages'
    ]
    LOOP
        IF EXISTS (
            SELECT 1 FROM pg_class c
            WHERE c.oid = to_regclass(target) AND c.relkind = 'r'
        ) THEN
            EXECUTE format('ALTER TABLE %s DISABLE ROW LEVEL SECURITY', target);
        END IF;
    END LOOP;
END $$;

-- 回滚 (需要恢复多用户时执行):
-- (仅对 relkind='r' 的表执行; devlogs/researches 为视图, 无需处理)
-- ALTER TABLE shared.records        ENABLE ROW LEVEL SECURITY;
-- ALTER TABLE shared.projects       ENABLE ROW LEVEL SECURITY;
-- ALTER TABLE shared.file_leases    ENABLE ROW LEVEL SECURITY;
-- ALTER TABLE shared.agent_messages ENABLE ROW LEVEL SECURITY;

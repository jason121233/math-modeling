/**
 * dsh-ultramath 最小类型声明（plugin_check 合规用，宽松类型）。
 * 与 lib/index.js 的导出保持一致；类型从宽（unknown/宽松签名），
 * 不作为运行时契约，仅满足「types 未声明」检查。
 */

/** 稳定 cordis 插件名。 */
export const name: string;

/** 公告区块依赖 systemPrompt 装配。 */
export const inject: string[];

/** 插件配置 schema（schemastery）：enabled / announceToAgent / skillRoot。 */
export const Config: unknown;

/** 挂载插件：同步技能树（唯一副作用），可选注入公告。 */
export function apply(ctx: unknown, config: unknown): void;

/** 面向模型的公告文案（≤120 token）。 */
export function ultramathGuidance(skillRoot?: string): string;

/** 本包根目录（含 SKILL.md 与 skills/ 技能资源）。 */
export function bundledSkillSourceRoot(): string;

/** 展开路径开头的 ~ / ~/ / ~\。 */
export function expandHome(path: string, home?: string): string;

/** 从给定环境解析 DSH 主目录（DSH_HOME 优先）。 */
export function resolveDshHome(env?: Record<string, string | undefined>, home?: string): string;

/** 从实时环境解析 DSH 主目录。 */
export function dshHome(): string;

/** 校验主入口 SKILL.md 结构契约，返回问题列表（空数组=合法）。 */
export function validateSkillMarkdown(text: string): string[];

/** 递归删除目录树 / 单个文件（force 语义；替代 rmSync(recursive)）。 */
export function removeTree(path: string): void;

/** 复制文件并保留 mtime：已知文本统一 LF，二进制保持原始字节。 */
export function copyFilePreserving(src: string, dest: string): void;

/** 递归复制目录树（逐文件 + 保 mtime；替代 cpSync(recursive)）。 */
export function copyTree(sourceDir: string, targetDir: string): void;

/** 两棵树内容是否完全一致（路径集合 + 逐文件字节）。 */
export function treeIsCurrent(sourceDir: string, targetDir: string): boolean;

/** 在 stagingRoot 内组装出技能树，返回组装目录（不触碰目标）。 */
export function stageSkillTree(sourceRoot: string, stagingRoot: string): string;

/** 校验暂存技能树是否满足运行时契约，返回问题列表（空数组=可落位）。 */
export function auditSkillTree(stagedDir: string): string[];

/** 幂等同步技能树，返回 { synced, current, failed, retired }。 */
export function syncSkillTrees(
  sourceRoot: string,
  targetRoot: string,
  options?: { retire?: string[]; lockWaitMs?: number },
): { synced: string[]; current: string[]; failed: { id: string; error: string }[]; retired: string[] };

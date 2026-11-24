# APMCM 基准缺口清单（MISSING）

> 原则：**拿不到就写明拿不到，不造、不补、不猜**。本文件逐条记录缺口、证据与对基准的影响。
> 生成日期 2026-11-24；对应 `manifest.json` 中 `status=failed` 或 `remote-only` 的条目。

## 1. 赛题附件缺失

| id | 年份/题号 | 缺什么 | 状态 | 证据 | 对评测的影响 |
|---|---|---|---|---|---|
| `attachment_2023_A_weiyun_zip` | 2023 / A | 题目要求的 `Attachment.zip` | **failed** | 题面原文：“the data file can be downloaded from the website: https://share.weiyun.com/T6FKbjLf”。腾讯微云分享页非直链，匿名 GET 只返回 HTML 壳（`Content-Type: text/html`，无 `%PDF-`/zip 头），无提取码与登录态无法下载。 | 该题正文提到“见附件”的图表数据在库内不可得，做题者只能看题面描述。评测器对 2023A 的 `data_files` 完整性只能判 `[]`，**不能据此扣分**，README 已说明。 |
| `attachment_2022_A_weiyun_zip` | 2022 / A | 题面提到的 `Attachment 1.zip` | **failed** | 题面原文：“Attachment 1.zip … https://share.weiyun.com/ubtXPGz0”，同上，微云壳页。归档仓库只随附了 `Attachment 2.xlsx`（已入库 18773B）。 | 与 2023A 同：附件不齐，题目正文可读、附件不可复现。 |
| `attachment_2024zh_A_data` | 2024 中文赛 / A | 官方数据目录 | **failed** | `wyj5114/apmcm-playbook` 的 2024 中文赛项目录只有 A/B/C 三个题面 PDF + C 题附件 1–6，没有 A 题数据；题面本身未列出附件文件名，无法确认官方是否另发数据包。 | 题面可读；若官方确有数据包，本基准缺该数据。 |
| `attachment_2024zh_B_train_csv` | 2024 中文赛 / B | `train.csv` | **failed** | 题面“附件 1：训练集 train.csv”，但归档仓库（`wyj5114/apmcm-playbook`）该目录下只有题面 PDF，无 csv；GitHub 搜索未找到同名公开直链。 | 洪水预测题的数据不可得 → 该题只可用于“读题/写作结构”维度，不可用于复现数值结果。 |
| `attachment_2024zh_B_test_csv` | 2024 中文赛 / B | `test.csv` | **failed** | 同上。 | 同上。 |
| `attachment_2024zh_B_submit_csv` | 2024 中文赛 / B | `submit.csv` | **failed** | 同上。 | 同上。 |

## 2. 题面 PDF 未入库（设计决定，非缺失）

`manifest.json` 的 17 条 `problem_source_pdf` 与 2 条 `handbook` 全部为 `status=remote-only`：
- 题面**正文**已抽取为 `problems/<year>/<P>.md`（17 题，含 2024 中文赛 A/B/C 与来自手册的 2021 C），入库的是可 grep 的文本，不是 PDF；
- 原始 PDF 体积大（2023A 8.4MB、2024C 2.5MB、两本手册 11.5MB/16.6MB 等）、且版权属 APMCM 组委会，**按“大文件不入库”约束**只记录 URL + sha256；
- 2021 C 题没有独立题面 PDF，其 `problem_source_pdf` 条目指向组委会《APMCM 参赛手册》（2024 版）第 30–31 页，与 `handbook_apmcm_2024_cn` 同一个文件（同一 `path`，下载一次两边都算 ok）；
- 需要原始 PDF 时跑 `python scripts/fetch_apmcm_corpus.py --include-remote --only problem_source_pdf` 按 manifest 落盘到 `benchmarks/apmcm/sources/problems/`。

## 3. 获奖论文：只有“手册选登节选”，没有全文

11 篇获奖论文 PDF 全部来自官方《亚太地区大学生数学建模竞赛参赛手册》（439 页，上外教务处公开托管），**是选登节选而非全文**：

| 论文 | 节选页数 | 原论文总页数（页脚） | 缺什么 |
|---|---|---|---|
| 2023A_apmcm2309364 | 40 | 41 | 末页 |
| 2023B_apmcm2307379 | 23 | 44 | 后半 21 页（模型求解与检验的大头） |
| 2023C_apmcm2303763 | 27 | 31 | 末 4 页 |
| 2024A_apmcm24200438 | 28 | 48 | 后半 20 页 |
| 2024B_apmcm24200636 | 28 | 72 | 后半 44 页（含附录） |
| 2024C_apmcm24200658 | 31 | 39 | 末 8 页 |
| 2024D_apmcm24207218 | 76 | 101 | 后半 25 页 |
| 2025A_apmcm25302425 | 29 | 46 | 后半 17 页 |
| 2025B_apmcm25304268 | 36 | 51 | 后半 15 页 |
| 2025C_apmcm25301412 | 27 | 55 | 后半 28 页 |
| 2025D_apmcm25310840 | 27 | 25 | 无（完整） |

**影响**：`human-scores.json` 与 `calibration.json` 只对“可见内容”负责；附录/完整参数表缺失会**系统性压低可复现性维度**（C 席），这一偏置已在 `human-scores.json` 的 `caveats` 和 `calibration.json` 的 `caveat` 中声明。公开渠道未见这些论文的完整版 PDF，故不补、不造。

## 4. 奖项等级不可考

组委会《参赛手册》全文（439 页）检索 `一等奖` / `特等奖` / `获奖` 命中 **0** 次，目录只用“2024 年B 题优秀论文”这类表述。因此：
- `awards/*.meta.json` 的 `award` 字段统一写 **“优秀论文（APMCM 组委会《参赛手册》选登）”**；
- 不写“一等奖/二等奖”，`award_note` 里说明依据；
- `human-scores.json` 的分数是**本仓库人工对照基线，不是官方分数**。

## 5. 中文原文缺口（英文场）

2020–2023 英文场赛题只有官方英文原文，未找到官方中文译本（组委会中文赛项是另一条赛道，2024 年才在归档中出现 A/B/C 中文题面）。处理方式：
- `problems/<year>/<P>.md` 的 `title` 用官方英文原名，另加 `title_zh` 并在行尾注释 **`# 编者译名，非官方译名`**；
- 正文保持英文原文，不改写、不翻译（避免“改写题意”）；
- README 的语料表明确标出哪些是英文原文、哪些是中文原文。

## 6. 未纳入范围的题目（不是缺口，是范围外）

以下在归档仓库里存在，但超出“2020–2024 每年 A/B/C”的目标，**未入库**：
- 2025 英文场 A/B/C/D（以及 2025C 关税数据 zip）；
- 2022 年 1 月场 D/E（2022 年 11 月场 A/B/C 已入库）；
- 2023 五岳杯（量子计算专项）；
- 2021 B 题的两篇 References PDF（参考文献，非题目附件）。

另需说明两点**不是缺口**的覆盖事实：
- **2020 年赛事只有 A、B 两题**。组委会《2020 年 APMCM 报名通知》原文：“竞赛题目共2道（A、B题）”，见 [北京图象图形学学会公告](http://www.bsig.org.cn/detail/2434)；归档仓库 2020 目录下也确实只有 A、B 两个 PDF。所以 2020 年不存在“C 题缺失”，只有 A/B 两题。
- **2021 C 题**在归档仓库里没有独立 PDF，已从组委会《APMCM 参赛手册》（2024 版，377 页，上外教务处托管）PDF 第 30–31 页取得英文原文，来源与页码写在 `problems/2021/C.md` 的 `source_url`/`source_locator` 里。

需要扩展时按 `manifest.json` 的 URL 补录即可，不改评测器。

## 7. 抽取瑕疵（不是缺失，但会影响用文本做题）

PDF 文本层抽取存在符号错误（**保留原始抽取结果，不擅自"修正"题意**）：
- 乘号 `×` 被抽成 `!`（如 2023B 的 `10m!3m!2m`）；
- 度数 `°` 被抽成 `"`（如 2023B 的 `40"`）；
- 公式在多篇获奖论文里被抽成碎片（如 `Q R T` 对应 `Q = RΔT`）。

2021 C 题来自手册排版（单栏、字号统一），抽取质量较好；仅把弯引号 `’ “ ”` 归一成 `' "`、并保留原页码行（`-28-`/`-29-`）以便回溯页位。

需要精确符号时以 `manifest.json` 里的 `source_pdf` URL 为准。

# 模板使用说明

这是一套供 Copilot 与 Claude Code 共用项目规则的配置起点，不是可直接启动的 Spring Boot 应用，也不是安装好的插件。

`project/` 下的项目模板面向日本团队，正文使用日语；本说明、`user/` 模板与仓库内手册仍保留中文。

## 前置条件与适用范围

- 模板支持 macOS / Linux / WSL 与原生 Windows 的命令和权限配置；目标项目需有 JDK、`pom.xml` 与 Maven Wrapper（`mvnw` / `mvnw.cmd`）。Windows 安装步骤见 [基础搭建](../docs/02-基础搭建.md#6-windows-两条路径)。
- 模板不注册任何 hook，结束会话不会自动编译；`.claude/hooks/verify-stop.py` 只是未注册的参考样例，见[下文](#可选-stop-hook-参考样例默认不启用)。
- Playwright MCP：Node.js / npx、浏览器安装条件；启动后在 `/mcp` 确认连接。
- 先记录 `claude --version`，用 `/doctor`、`/permissions`、`/hooks` 检查配置。模板测试不等于在每个 Claude Code 版本上验证过。
- 规则同步脚本需要 Python 3.9+，仅使用标准库；原生 Windows 的 Python 命令可用 `py` 或已安装的 `python`。
- 本仓库不是 Maven 工程，不应在本仓库根目录运行模板的 compile hook。

## 安装与适配

1. 用[安装脚本](../scripts/install.py)把 `project/` 合并到目标项目（Python 3.9+，跨平台）。三个脚本（`sync_rules.py`、`htmx-check.mjs`、`xlsx2ai.py`）随模板装进目标项目的 `scripts/`。

   ```bash
   python3 scripts/install.py project /path/to/your-project                   # 预演，只打印计划
   python3 scripts/install.py project /path/to/your-project --diff            # 预演，并打印每个 conflict 的差异
   python3 scripts/install.py project /path/to/your-project --apply           # 写入 create / merge
   python3 scripts/install.py project /path/to/your-project --apply --with-workflows   # 连同 GitHub workflows
   ```

   | 输出 | 条件 | 处理 |
   |---|---|---|
   | `create` | 目标没有该文件 | 原样复制 |
   | `skip` | 内容相同 | 不动 |
   | `merge` | `.claude/settings.json`、`.mcp.json` | 只追加缺失的 allow/deny/ask 规则与 MCP server，已有值优先，不写入 `hooks`；JSON 按 2 空格重新格式化 |
   | `merge` | `.gitignore` | 缺失行插到文件开头，已有规则在后、继续优先（追加到末尾会让模板的 `.env.*` 盖掉已有的 `!.env.example`）；保留原换行 |
   | `merge` | `.gitattributes` | 缺失行追加到末尾，使 `mvnw` 等具体规则盖过 `* text=auto` 这类泛规则；同模式被覆盖时提示 |
   | `conflict` | 其余内容不同的文件，以及目标文件本身是符号链接（含悬空链接）或目录 | **不改动**，用 `--diff` 对比后手动合并。路径中间的目录链接（如共享的 `.claude/`）会照常跟随并写入其指向的目录 |
   | `optional` | `.github/workflows/` 下目标尚不存在的文件 | 默认不安装，见下文 [GitHub workflows](#github-workflows) |
   | `optional` | `screen-tests/` 下目标尚不存在的文件 | 默认不安装；加 `--with-screen-tests` 安装，见 [14 · 改修流程与画面试验](../docs/14-改修流程与画面试验.md) |
   | `error` | 写入失败（例如路径上有同名文件） | 其余文件照常写入，退出码 1 |

   已有的 `Bash(./mvnw *)` 等宽泛规则或与模板 deny/ask 冲突的 allow 会在输出中提示。脚本不删除任何文件，合并后仍须 `git diff` 审查再提交。不用脚本时按相同规则逐项手动合并，不要整目录覆盖。
   导入并填写完成后运行 `python3 scripts/install.py doctor /path/to/your-project --run-checks`：检查 AGENTS.md 是否还有 TODO、CLAUDE.md 是否导入 AGENTS.md、权限规则与 MCP 配置有无风险、Copilot 镜像是否同步、`.env` 是否误入库；有 `fail` 时退出码为 1。不加 `--run-checks` 时只读文件、不执行目标项目的脚本，规则同步、guard、知识与设计书对照显示为 `skip`（未检查，不等于通过）。
2. AGENTS.md 的“チーム共通ルール”跨系统原样复制；只在“本システム固有情報”填写 JSP / HTMX / 两者并用、版本、样例路径、启动方式与测试类。MyBatis 项目保留 Mapper，不引入 JPA；外部 Tomcat/WAR 使用自己的部署命令。CLAUDE.md 保持 `@AGENTS.md` 导入，只放 agent 需要的 Claude Code 补充；给人看的配置说明在 [`.claude/README.md`](project/.claude/README.md)（日文，不会加载进会话）。
3. 手动运行目标项目的 `./mvnw -q compile`、相关测试和 `./mvnw verify`；Windows CMD 用 `mvnw.cmd`，Git Bash 用 `./mvnw.cmd`，PowerShell 用 `.\mvnw.cmd`，参数相同。先解决环境问题，再考虑可选 hook。
4. 按需合并 `.mcp.json`。默认只有隔离的 Playwright（本地进程）；不做页面验证的项目直接移除。
5. Context7 / DBHub / GitHub 是 [可选配置](mcp.optional.json)。Context7 与 GitHub 是远程服务，启用前须获公司批准。只合并需要的 server，并在启动前提供 `DATABASE_URL` / `GITHUB_PERSONAL_ACCESS_TOKEN`；DBHub 只能用开发/测试库的只读账号。Context7 需要认证时可按其官方文档加 `CONTEXT7_API_KEY` header。
6. GitHub 集成按下面的 workflow 分别配置认证：交互模式使用 Claude GitHub App，自动评审示例使用只读 workflow token；两者都需模型凭据。安装脚本默认不复制它们，需要时加 `--with-workflows`。

## HTMX 页面检查脚本

[`project/scripts/htmx-check.mjs`](project/scripts/htmx-check.mjs) 用 Playwright 打开真实页面：填写 → 点击 → 等待 `--expect` 目标被替换（或出现 `--contains` 文本）→ 检查 `--absent`（例如登录页文字未塞进片段）、`htmx:targetError` / `responseError` / `swapError` 等错误事件、console 错误 → 可选截图。退出码 `0` 合格、`1` 断言失败、`2` 参数/浏览器/服务不可达等“验证未完成”，不能把 2 当成通过。

```bash
npm install --no-save --no-package-lock playwright   # Playwright MCP 已要求 Node；按团队固定版本
npx playwright install chromium
node scripts/htmx-check.mjs --url http://localhost:8080/orders/new \
  --fill "#name=テスト" --click "#submit" --expect "#order-form" \
  --contains "登録しました" --absent "ログイン" --screenshot target/htmx-check/success.png
```

每次运行验证一次交互；成功提交、校验失败回填、会话失效分别运行。

需要登录的页面先用合成数据的测试账号保存一次登录态，再用 `--storage-state` 传入；加 `--clear-cookies` 会在页面打开后、点击前清掉 cookie，用来验证会话失效时登录页没有被塞进片段：

```bash
npx playwright codegen --save-storage=target/htmx-check/state.json http://localhost:8080/login
node scripts/htmx-check.mjs --storage-state target/htmx-check/state.json --url ... --click "#submit" --expect "#order-form" --contains "登録しました"
node scripts/htmx-check.mjs --storage-state target/htmx-check/state.json --clear-cookies --url ... --click "#submit" --expect "#order-form" --absent "ログイン"
```

登录态文件含 cookie，不要提交。第三条命令的含义取决于项目的会话失效契约：若约定返回 401 并由前端跳转，片段不会被替换，应改为断言项目约定的结果。

本仓库测试分两组：模拟 htmx 事件的本地页面验证判定逻辑；CI 的 Ubuntu 浏览器 job 还用 npm 安装的真实 `htmx.org@2.0.11` 与模拟服务端，验证成功替换、`hx-target` 不存在（`htmx:targetError`）、默认不替换 422、[04 专项](../docs/04-java-spring-htmx-jsp.md#4-htmx-校验失败必须验证响应替换) 中的 422 `responseHandling` 配置能替换错误片段，以及登录页塞进片段会被判 NG。该 job 设置 `HTMX_CHECK_REQUIRED=1`，缺少依赖即失败而非跳过。Chromium 把 4xx/5xx 响应记成 console 错误，脚本忽略这类状态日志，由 `htmx:responseError` 判断 htmx 是否视为错误。这些测试不代替目标项目页面的验收。

## Excel 设计书转换脚本

[`project/scripts/xlsx2ai.py`](project/scripts/xlsx2ai.py) 把 `specs/` 下的 .xlsx/.xlsm 转成 `specs-ai/`：按 sheet 拆分的 Markdown（表还原成 Markdown 表、地の文按缩进成为列表、图形流程图以 Mermaid 嵌入）、同名的 ExStruct light JSON（需要单元格位置时用）以及目次。原本变化或生成文件缺失时重转对应的工作簿，原本删除时清理对应输出。`--check` 可在 CI 中检查这些情况。需 Python 3.11+ 与 `pip install "exstruct==0.9.1" "excel2md==2.3.0"`。模板 settings 同时 deny `Read(/**/*.xlsx)` / `Read(/**/*.xlsm)`，避免 AI 直接读原本。实测数据、人工处理项与 MCP 定位见 [11 · Excel 设计书](../docs/11-Excel设计书.md)。

## 确定性检查（guard）与纠正流程

[`project/scripts/guard.py`](project/scripts/guard.py) 按 [`project/config/guard/rules.json`](project/config/guard/rules.json) 检查代码，只用标准库（Python 3.9+）。退出码 `0` 通过、`1` 有新违规、`2` 规则或配置有误（未完成检查，不能当成通过）。每条规则带修法（`message`）、来源（`origin`）和真实错误样例（`examples`），每次运行先自检样例。

- **导入已有项目**：先运行 `python3 scripts/guard.py`。既有违规多时，由人执行一次 `python3 scripts/guard.py --init-baseline`，接受现状；此后件数只减不增，修好后用 `--update-baseline` 收紧。基线写入 `config/guard/baseline.json`，请提交。
- **例外**：由人登记在 `config/guard/allow.json`（规则、文件、违规行里的文字、期限 1 年内、批准人、理由）。一条例外只接受一处违规，同样的写法有两处就登记两条。写在源码注释里的 `guard:allow` 会被当成违规，因为 agent 不经批准就能写。
- **权限**：检查、`--list`、`--update-baseline` 预先允许；`--init-baseline` 与编辑 `config/guard/`（规则、基线、例外）为 ask。
- **CI**：`ci.yml.example` 在构建前运行 guard；`install.py doctor --run-checks` 也会运行它；`doctor` 还会核对 AGENTS.md 里 `〔guard: id〕` 标注的规则都存在。
- **增长规则**：人纠正 agent 后，skill [`correct`](project/.claude/skills/correct/SKILL.md) 按“设计 → 类型 → guard 规则 → 测试 → 文字”的顺序落地，并在 AGENTS.md 标注。
- **功能地图**：[`project/docs/feature-map/`](project/docs/feature-map/README.md) 与 skill [`feature-map`](project/.claude/skills/feature-map/SKILL.md)。一个功能一个文件，写可执行的命令与合格结果；code-reviewer 与 [PR 模板](project/.github/pull_request_template.md)从这些证据开始。

- **ArchUnit 与 PMD**（`./mvnw verify` 里运行）：guard 只做文本匹配。看依赖关系的规则放 [`ArchitectureTest.java`](project/src/test/java/ArchitectureTest.java)（`--with-archunit` 安装；默认包、按 Spring 注解判层），JSP 的转义检查放 [`config/pmd/jsp-ruleset.xml`](project/config/pmd/jsp-ruleset.xml)。安装脚本不改 `pom.xml`，按 [`config/quality/pom-snippet.xml`](project/config/quality/pom-snippet.xml) 手动加入。既有违规多时：ArchUnit 用 `FreezingArchRule`，PMD 把 `maxAllowedViolations` 设为当前件数，之后只减不增。`doctor` 会核对 AGENTS.md 里 `〔ArchUnit: …〕`、`〔PMD: …〕` 标注的规则是否真的在运行。
- **PR 上的注释**：CI 示例用 `guard.py --format github`，违规显示在 PR diff 的对应行。

背景、起始规则一览、结合了哪些开源项目、刻意不做的事见 [15 · 纠正变成检查](../docs/15-纠正变成检查.md)。

## 画面试验与 Excel 修改

- `--with-screen-tests` 安装 [`project/screen-tests/`](project/screen-tests/README.md)：一个固定了 [midscene-poc](https://github.com/zhuyihenzheng/midscene-poc) 提交 SHA 的 Node 项目。它不随默认安装，因为需要 Node、浏览器和从 GitHub 取包。
- [`project/scripts/xlsx_patch.py`](project/scripts/xlsx_patch.py) 按变更指示（JSON）改 Excel，只用标准库。`apply` 写入前自检，`diff --expect` 核对人的修改。
- skill [`change-flow`](project/.claude/skills/change-flow/SKILL.md) 把设计书、实现、单体测试、画面试验、试验书串成一条流程。
- `xlsx_patch.py` 的 `table.append` 在表下的空行追加行（沿用最后一行的格式；没有空行就停下，不插入行）。
- [`project/scripts/spec_sync.py`](project/scripts/spec_sync.py) 按 `config/spec-sync.json` 比较设计书的表（含 `xlsx2ai.py` 生成的 Markdown）与代码里用正则取出的值，报告实现遗漏、设计书漏改、值不同、同一个 ID 在代码里有两个值，以及 `{0}` / `{1}` 颠倒。
- [`project/scripts/verify.py`](project/scripts/verify.py) 按 [`project/config/verify.json`](project/config/verify.json) 选择并执行检查，用法见 [17 · 统一验证](../docs/17-统一验证.md)。`mybatis_check.py` 与 `page-check.mjs` 是其中的两项，也可以单独运行。
- [`project/scripts/impact.py`](project/scripts/impact.py) 调查改动的影响范围，用法和局限见 [16 · 影响调查](../docs/16-影响调查.md)。
- [`project/scripts/change_record.py`](project/scripts/change_record.py) 与 skill [`legacy-change`](project/.claude/skills/legacy-change/SKILL.md)：改既有代码的流程和改修记录，见 [18 · 旧代码改修与完整案例](../docs/18-旧代码改修与完整案例.md)。
- [`project/scripts/junit_report.py`](project/scripts/junit_report.py) 从 `target/surefire-reports/` 生成 単体テスト成績書（Markdown 与 Excel），观点取自测试的 `@DisplayName`。一件都没有实际执行（0 件或全部跳过）时判定为“未検証”，退出码 2。

## 越用越准：项目知识与度量

- skill [`knowledge`](project/.claude/skills/knowledge/SKILL.md)：每次作业结束时，把这次确认过的事实写回 [`project/docs/knowledge/`](project/docs/knowledge/README.md)：用语集（委托里的业务用语 ↔ 画面项目名、类名、表名）与代码地图（功能 ID ↔ 画面、Controller、设计书、测试、注意点）。作业开始时先读它们。
- [`project/scripts/knowledge_check.py`](project/scripts/knowledge_check.py)：知识里写的路径不存在、功能 ID 不在功能地图里、用语重复时失败（CI 示例与 `doctor --run-checks` 都会运行），不让过期的知识误导下一次作业。
- [`project/scripts/ai_metrics.py`](project/scripts/ai_metrics.py)：用 `gh` 取已合并的 PR，按月统计 AI 的 PR 的一次通过率、评审后的返工提交数、变更要求数，并从 git 历史统计新增的 guard 规则与知识更新次数。一次通过率上升、返工下降，才说明“越来越准”。

背景、分工与验证范围见 [14 · 改修流程与画面试验](../docs/14-改修流程与画面试验.md)。

## 规则维护与 Copilot 兼容范围

Copilot 能直接共用的文件、需要在 GitHub 设置里做的事（内容排除、setup steps、CODEOWNERS）、以及对 Copilot 不起作用的 Claude 专用配置，见 [06 · 团队协作](../docs/06-团队协作与ci.md#copilot-能共用什么2026-11-23-核对) 与导入方的 [`config/copilot/README.md`](project/config/copilot/README.md)。

AGENTS.md 是项目规则的唯一事实来源；`.github/copilot-instructions.md` 只保留必守摘要，修改共通规则时同时核对摘要。路径细则只改 `.claude/rules/*.md`，由脚本转换 `paths:` 列表为 Copilot 的 `applyTo`，正文原样生成；不要直接编辑 `.github/instructions/` 镜像。

[`project/scripts/sync_rules.py`](project/scripts/sync_rules.py) 省略参数时处理它自己所在的项目（`scripts/` 的上一级），所以同一条命令在目标项目和本仓库都成立；也可以显式传入其他项目根路径。

```bash
python3 scripts/sync_rules.py              # 目标项目根
python3 scripts/sync_rules.py --check
python3 templates/project/scripts/sync_rules.py --check   # 本模板仓库根
```

原生 Windows 将 `python3` 换为 `py` 或 `python`，参数相同。每次编辑路径规则后先生成、再 check；目标项目 CI 也应执行 `--check`，不同步时退出 1，不写文件。脚本支持现有的 `paths:` 块列表（双引号、单引号或简单无引号 glob），不解析任意 YAML；无效输入退出 2。输出 UTF-8 / LF；删除源规则后只清理带脚本标记的镜像，其他自有指令保留。

Copilot 的 IDE、agent 与 code review 是否同时读取 AGENTS.md、支持哪些路径指令取决于版本与入口，**以 GitHub 官方文档为准**：见[仓库自定义指令](https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/add-custom-instructions/add-repository-instructions)。部分入口可能只读取 copilot-instructions.md，因此不能只留下“去读 AGENTS.md”一句话。Claude Code 通过[官方支持的 `@path` 导入](https://code.claude.com/docs/en/memory#import-additional-files)读取 AGENTS.md；真实加载情况仍需在所用版本验收。多系统推广分工见[团队协作](../docs/06-团队协作与ci.md#6-copilot-与-claude-code-共存--多系统推广)。

本地 npm server 已固定为审查时 registry 返回的版本；这仅固定直接版本，不锁定全部传递依赖，不代表已完成 server 端到端兼容性验证。升级需重新验证；HTTP MCP 服务由提供商更新。

原生 Windows 启动 `npx` 类型的 MCP server 时，可能需要通过 `cmd /c npx ...` 调用。仅在 Windows 的目标配置中将该 server 的 `command` 改为 `cmd`，并在原 `args` 前加 `"/c", "npx"`。例如 Playwright（保留原版本和参数）：

```json
{
  "command": "cmd",
  "args": ["/c", "npx", "-y", "@playwright/mcp@0.0.85", "--isolated"]
}
```

此片段是单个 server 的配置，放在 `mcpServers.playwright` 下；[可选配置](mcp.optional.json) 中的 `npx` server 同理。仓库的跨平台 `.mcp.json` 保持原样；以目标环境 `/mcp` 实测和[官方 MCP 文档](https://code.claude.com/docs/en/mcp)为准。

## 可选 Stop hook 参考样例（默认不启用）

`settings.json` 没有 `hooks` 键，复制模板不会注册任何 hook：参考脚本依赖 POSIX 进程组，原生 Windows 无法直接使用，而模板要同时支持两类平台；编译通过也不等于验证通过。所以验证命令显式执行、合并门禁交给 CI。本节是这件事的唯一说明，其他文档只链接到这里。

`.claude/hooks/verify-stop.py` 是保留的参考样例，需要 Python 3.9+ 和可执行 `mvnw`，使用 POSIX 进程组。以下 JSON **仅供 macOS / Linux / WSL 用户自行选择启用**：先检查参考脚本和目标项目的手动编译，再将此 `hooks` 字段合并到目标 `.claude/settings.json` 的顶层（保留既有权限配置）。原生 Windows 需要用户先改写脚本的命令、信号与进程管理，不要直接启用本样例。

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "python3 \"$CLAUDE_PROJECT_DIR/.claude/hooks/verify-stop.py\"",
            "timeout": 120
          }
        ]
      }
    ]
  }
}
```

以下行为仅适用于用户手动注册后的 POSIX 参考样例，不代表模板已启用：

- Stop hook 优先使用 `CLAUDE_PROJECT_DIR`，否则从脚本调用路径定位项目根（不解析共享 hooks 的符号链接），在该根目录运行 `./mvnw -B -q compile`，不使用 `-o`，允许首次下载依赖；首次使用最好先手动预热依赖。
- 编译超时 90 秒，hook 外层超时 120 秒；大工程需要同时增大两处限制。超时和收到 SIGTERM / SIGINT / SIGHUP 时，仅在 Maven leader 仍存活时向进程组发终止信号，退出竞态的 ESRCH/EPERM 不抛异常；回收 leader 后不再向可能复用的 PGID 发信号。wrapper 提前退出后遗留的后台进程由 wrapper/调用方负责清理。SIGKILL 无法捕获，调用方须负责清理整棵进程树。
- 扫描完整日志分类：包含 Maven compiler 的 `:compile` 目标及 `Compilation failure`，且没有 `invalid target/source release` 或 `release version N not supported` 等 JDK 不匹配诊断时，首次退出码 2，仅附日志末尾最多 8000 字节供修复；`stop_hook_active=true` 时仍重新编译，若再次确认编译失败则用 `continue:false` / `stopReason` 报告失败并结束。
- 缺少 pom/wrapper、无执行权限、启动错误、超时、中断、依赖/环境错误及无法分类的非零退出：返回 0 与 `systemMessage` 警告“コンパイルの検証は完了していません”，不请求额外模型轮次，也不表示通过。超时、JDK 不匹配及未知非零退出只显示简短摘要与手动编译命令，不附原始日志。诊断识别刻意保守；自定义编译器等未识别情况需人工运行构建，CI 必须通过。
- 若手动注册，样例会在每次正常结束时检查（包括只改文档的会话）。团队可改为按变更判断，但须覆盖暂存、未暂存、新文件与多模块情况。
- 没有默认格式化 hook：原模板的 `spotless:apply || true` 会吞错，还可能改到任务之外的文件。先确认项目已配置 formatter，再显式运行项目的格式化命令和 check；失败必须报告。
- compile 不运行测试，也不验证 JSP 渲染；**CI 的 verify、页面交互断言与分支保护才是合并门禁**。用户中断、hook 超时/禁用等场景也不能视作验证通过。

macOS / Linux / WSL 可在目标项目根手动测试参考样例（无需注册 hook，编译实际会执行）：

```bash
printf '%s\n' '{"stop_hook_active":false}' | python3 .claude/hooks/verify-stop.py
```

## 权限语义

- 默认没有 `Bash(./mvnw *)`：它会顺带允许 deploy、任意插件目标等。定向测试命令按需确认；即便允许的 Maven 命令也会执行仓库里的构建逻辑，只在信任的 checkout 中运行。
- Windows 的 Bash allow 同时列出 `mvnw.cmd` 与 `./mvnw.cmd` 的精确命令；[官方权限文档](https://code.claude.com/docs/en/permissions#powershell)已支持 `PowerShell(...)` 语法，因此也提供 `.\mvnw.cmd` 的同等规则。旧版 CLI 是否提供 PowerShell 工具以安装版本为准，用 `/permissions` 核对；Bash 规则不会自动匹配 PowerShell 命令。
- `/**/.env` 和 `/**/.env.*` 覆盖根目录与子目录，不再重复列出 `/.env*`。项目 `.claude/settings.json` 的 `/` 锚定主工作目录，不是 `.claude` 目录；请从项目根/worktree 根启动。通过 `--settings` 传入的文件有不同锚定语义，见[官方权限说明](https://code.claude.com/docs/en/permissions)。`credentials` / `secret` 文件名规则是示例，可能误伤业务类名，须按实际凭据路径调整。
- 官方文档说明 Windows 路径先规范化为 POSIX 形式再匹配，因此这些规则继续使用正斜杠 `/`；真实 Windows 上的 deny 匹配仍待验收，不能把模板字符串断言当成权限引擎测试。
- force push 的 deny 覆盖 `--force` 与 `-f` 出现在参数前后的写法，不拦 `--force-with-lease`（未列入 allow，仍会询问）。Bash 规则只匹配命令文本，换一种调用形式即可绕开，真正的保护是远端的分支保护规则。
- 迁移目录使用 `ask`，允许确认后新增迁移；原来的整个目录 `deny` 会把新增一起拦住。已合并迁移的不可变性由 Flyway/Liquibase 校验、CI 与人审保证。
- 路径规则不覆盖所有任意脚本/MCP/hook 的访问；`rm -rf` 与 force push 的 Bash deny 也不是完整命令防火墙。需 OS 沙箱、最小凭据和项目外密钥管理配合，见 [权限说明](../docs/02-基础搭建.md)。
- Hook 本身以当前用户身份运行，不能把 settings 中的工具权限当作 hook 的执行限制。

## GitHub workflows

| 文件 | 使用方式 |
|---|---|
| `project/.github/workflows/claude.yml` | `@claude` 评论/评审/新 issue 触发，可修改代码；默认 20 轮、5 美元、20 分钟。**提交后即生效**，未配置 App 与密钥时每次 `@claude` 都会触发一次失败的 job |
| `project/.github/workflows/ci.yml.example` | 导入方自己的构建门禁：`sync_rules.py --check` 与 `./mvnw -B verify`。不调用任何 AI 服务，改名为 `ci.yml` 并设为 required check 后才构成合并门禁 |
| `project/.github/workflows/claude-review.yml.example` | 明确需要自动评审时才改名为 `.yml`；带独立 prompt，只评审同仓库非草稿 PR，结果在 Actions 日志；15 轮、3 美元、20 分钟 |
| `project/.github/workflows/copilot-setup-steps.yml.example` | 只在使用 GitHub Copilot 云端 agent 时需要，默认不安装，另用 `--with-copilot-cloud-agent` 安装；改名为 `copilot-setup-steps.yml` 并合并到默认分支后，在 agent 开始前装好 Python 转换依赖、Playwright 与 Chromium、Maven 依赖。不调用模型 |

安装脚本默认把这些都列为 `optional` 而不复制。前三个确认要用 GitHub 自动化后用 `--with-workflows` 安装；Copilot 云端 agent 的环境与之分开，不随 `--with-workflows` 安装。两个 Claude workflow 保留 action 默认的触发者写权限检查与 bot 限制。预算数字是模板起点，按团队调整。美元限制不能替代账号/组织支出控制。

交互模板的 `id-token: write` 用于默认 GitHub App 认证；`additional_permissions: actions: read` 与 job 的同名权限一并配置，App 安装也须允许。自动评审模板显式传入只读 `${{ github.token }}` 作为 `github_token` 和 `GH_TOKEN`，不使用 App/OIDC；先通过 `gh pr view/diff` 检查读取权限，失败就终止，不调用模型。API key 使用 `anthropic_api_key`；订阅 OAuth 改成 `claude_code_oauth_token: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}`。不能只换 Secret 名而保留错误的 input。

自动评审模板检出可信 base；Read/Grep/Glob 只能看到 base，以 PR diff 的新增侧 hunk 计算 HEAD 行号。缺少 diff 外的 HEAD 上下文时报告评审不完整，不猜测。它刻意不检出 PR head 执行代码；fork PR 不运行，不为获取 secrets 改用 `pull_request_target` 执行 fork 代码。要自动发评论，按官方独立的 code-review 示例配置工具与权限。交互模板创建的 App token 权限还取决于安装授权；自动评审模板显式传入 workflow token，避免继承更广的 App 权限。

## 本仓库验证

```bash
python3 -m pip install -r requirements-dev.txt
python3 -m unittest discover -s tests -v
```

测试覆盖模拟 Maven 的成功/编译错误/环境错误/重试/超时/信号中断及子进程清理、环境变量/符号链接/空格/子目录路径，以及 JSON、workflow 关键配置、agent/skill/rule frontmatter、CLAUDE.md 行数预算、文档相对链接、AGENTS.md 分层/导入与 Copilot 规则同步，和安装脚本的预演/复制/JSON 与行合并/冲突保留/CRLF 保留/文件符号链接不写穿/写入失败报告/workflow 按需安装。它们不调用 Claude API，不消耗模型额度。CI 的 `sample-app` job 另在真实 Spring Boot + JSP + HTMX 示例应用上执行安装、`./mvnw verify`、Stop hook 与页面检查（见[审查记录](../docs/09-审查与修复.md#第四轮真实-spring-boot--jsp--htmx-端到端验证)），但示例应用不代替你的业务项目验收。

CI 另有三项检查：`ruff check`（三平台）、actionlint（本仓库 workflow 与两个 workflow 模板）、对固定版本的 Playwright MCP 与 DBHub 做 MCP 握手并列出工具（`tests/test_mcp_servers.py`，需访问 npm registry，本地默认跳过，设 `MCP_SERVERS_REQUIRED=1` 运行）。

CI 矩阵包含 Linux / macOS / Windows。`tests/test_hooks.py` 仅测试 POSIX 参考脚本，在原生 Windows 整个模块跳过；模板测试在三平台运行。Windows 本地用 `py -m pip install -r requirements-dev.txt` 和 `py -m unittest discover -s tests -v`（或对应的 `python`）。尚未在真实 Windows 验收 Claude Code、Maven 或 MCP。

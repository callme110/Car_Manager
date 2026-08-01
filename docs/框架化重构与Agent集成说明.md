# 车管家框架化重构与 Agent 集成说明

## 1. 选型结论

车管家采用“模块化单体 + Agent 服务”的结构：

| 层 | 采用技术 | 作用 |
|---|---|---|
| 前端 | Vue 3、TypeScript、Vite、Vue Router、Pinia | 组件、路由、权限导航和跨页面状态 |
| 企业 UI | Element Plus | 表格、表单、抽屉、弹窗和加载状态 |
| 图表 | ECharts（SVG 渲染） | 月度销售/利润趋势、品牌利润贡献 |
| 后端 | FastAPI、Pydantic、Uvicorn | HTTP 路由、依赖注入、参数校验和 OpenAPI |
| 领域层 | 现有 Python 业务函数 | 车辆、库存、销售、利润和估价公式 |
| 数据层 | SQLite 单实例 | 当前门店经营数据；多门店阶段再评估 PostgreSQL |
| Agent | 现有会话服务 + 确定性估价引擎 | 自然语言补问、样本检索、预算计算和解释 |

Vue 官方当前推荐通过 `create-vue` 创建基于 Vite 的 TypeScript 项目；Vite 负责开发时热更新和生产构建。FastAPI 原生使用 OpenAPI/JSON Schema，并可用依赖函数表达身份与权限。选型参考：[Vue TypeScript 指南](https://vuejs.org/guide/typescript/overview)、[Vite 指南](https://vite.dev/guide/)、[FastAPI 特性](https://fastapi.tiangolo.com/features/)、[Pinia](https://pinia.vuejs.org/introduction.html)、[Vue Router](https://router.vuejs.org/guide/)。

没有选择 Next.js，是因为该系统不需要 SEO 或服务端渲染，而且已有 Python 算法和 Agent；再增加 Node 服务端只会形成两套后端。没有立即迁移 Django，是因为其 Admin 更适合数据管理后台，而车管家是库存、成交和估价组成的流程型系统。LangGraph 更适合长时间运行、可恢复、需要人工审批的复杂状态图，当前对话估价尚不需要这层重量。[LangGraph 说明](https://docs.langchain.com/oss/python/langgraph/overview)

## 2. 当前结构

```mermaid
flowchart LR
    UI["Vue 3 SPA"] --> API["FastAPI 路由"]
    API --> RBAC["Cookie 会话与 RBAC"]
    API --> DOMAIN["车辆/库存/销售/利润领域函数"]
    API --> AGENT["估价 Agent 服务"]
    AGENT --> RETRIEVE["历史成交与外部样本检索"]
    AGENT --> ENGINE["确定性价格推演"]
    DOMAIN --> DB["SQLite"]
    RETRIEVE --> DB
    ENGINE --> DB
```

“模块化单体”可类比为一栋只有一个大门、内部有多个独立办公室的建筑。它仍是一个部署单元，因此运维简单；车辆、财务和 Agent 通过明确接口分工，因此不会继续堆进同一个 HTTP Handler。

主要目录：

```text
frontend/                    Vue 3 + TypeScript 源码
car_manager/fastapi_app.py  FastAPI 路由、鉴权和静态托管
car_manager/web.py          Uvicorn 启动入口
car_manager/app.py          现阶段复用的领域函数和旧回退服务
car_manager/agent.py        Agent 会话与工具调用
car_manager/web_dist/       Vite 生产构建产物
AGENTS.md                   后续 Codex 多 Agent 协作规则
```

## 3. 多 Agent 的两个含义

项目需要区分“开发多 Agent”和“业务多 Agent”：

- 开发多 Agent：多个编码 Agent 并行审查前端、后端、权限和测试。项目根目录 `AGENTS.md` 已规定跨边界任务默认拆为 2-4 个独立子任务，再由主 Agent 集成。
- 业务多 Agent：系统内由车辆信息提取、可比样本检索、车况风险和定价协调四类职责协作。当前版本仍由一个可解释工作流顺序执行这些职责，避免为简单对话过早引入复杂编排框架。

后续接入 OpenAI Agents SDK 时，应放在适配器之后。该 SDK 提供工具、会话、交接和追踪能力，但价格仍不得由语言模型直接生成。[OpenAI Agents SDK](https://openai.github.io/openai-agents-python/)

## 4. 估价边界

Agent 负责把自然语言转成结构化车辆画像、选择检索策略并解释结果；最高收车预算继续由确定性公式计算：

$$
B_{max}=\hat{S}-C_{repair}-C_{holding}-C_{fee}-R_{condition}-\Pi_{target}
$$

其中 $\hat{S}$ 是证据支持的预计零售价，$C$ 是整备、持有和交易成本，$R$ 是车况风险准备，$\Pi$ 是目标利润。对偶概念是“模型直接报一个价格”：它看似聪明，但无法保证利润底线，也难以审计，因此被明确禁止。

若同车型、同品牌或外部市场样本均不足，Agent 必须拒绝猜价。缺数据不是低价或高价信号，而是“不确定性过大”的信号。

## 5. 迁移策略

本轮采用渐进式迁移：FastAPI 接管全部 API 和主入口，Vue 接管角色化工作区，旧页面保留在 `/legacy`。数据库表、利润口径和估价算法没有同时重写，降低了行为偏差风险。

后续建议顺序：

1. 为请求和响应补齐 Pydantic DTO，并从 OpenAPI 生成前端类型。
2. 把 `app.py` 逐步拆成 `services` 和 `repositories`，每次只迁移一个领域。
3. 引入正式数据库迁移版本；不要与 ORM 切换同时进行。
4. 多门店或多写实例出现后，将 SQLite 切换为 PostgreSQL。
5. 需要长任务、审批和故障恢复时，再评估 LangGraph；仅需工具调用和追踪时优先 OpenAI Agents SDK。

## 6. 验证入口

```powershell
python -m unittest discover -s tests -v
npm --prefix frontend run typecheck
npm --prefix frontend run build
python -m car_manager.web --host 127.0.0.1 --port 8000
```

- 页面：`http://127.0.0.1:8000`
- 就绪检查：`http://127.0.0.1:8000/health/ready`
- OpenAPI：`http://127.0.0.1:8000/api/openapi.json`
- 旧页面回退：`http://127.0.0.1:8000/legacy`

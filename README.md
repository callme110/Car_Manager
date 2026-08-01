# 车管家

车管家是面向二手车和汽车销售门店的车辆经营数据系统，围绕“一车一档”连接购入、库存、调价、成本、销售、利润和经营分析。

当前版本包含：

- 车辆档案与受控附件上传。
- 独立库存管理、60/90 天风险分层、调价和状态轨迹。
- 成本费用与多条件查询。
- 销售登记、利润核算和客户电话脱敏展示。
- 月度经营、库存周转率、品牌/车型/价位段分析。
- 30 天售出概率、在库车评分和候选采购评估。
- AI 收车顾问：自然语言补问、内部历史与外部市场样本检索、三档收车预算和采购草稿。
- 100 条可追溯外部市场测试样本；与内部经营账隔离，不影响库存、销售和利润报表。
- 100 辆可复现经营模拟案例生成器；覆盖成本、销售、利润、库存风险和全部价位段，并醒目标注为模拟业绩。
- 可选 OpenAI Responses API 结构化字段提取；价格始终由本地确定性引擎计算。
- 老板、销售员、只读访客三类角色工作区；前后端同时执行模块权限。
- 改密、登录限流、操作日志、CSV 与整库 JSON 备份。
- Vue 3 + TypeScript 角色化单页应用，以及 FastAPI/OpenAPI 后端。

## 启动

需要 Python 3.10+ 和 Node.js 20.19+。首次运行安装依赖并构建前端：

```powershell
python -m pip install -r requirements.txt
npm --prefix frontend install
npm --prefix frontend run build
python -m car_manager.web --host 127.0.0.1 --port 8000
```

访问 `http://127.0.0.1:8000`。

首次登录：

```text
用户名：admin
密码：admin123456
```

本地演示库另提供销售员账号：

```text
用户名：sales_demo
密码：SalesDemo2026!
```

老板登录后可查看经营、销售、库存和财务报表；销售员登录后默认进入销售工作台，只能使用车辆档案、库存管理和 AI 收车顾问。

登录后应立即在“系统设置”修改初始密码。生产环境还应设置：

```powershell
$env:ADMIN_USERNAME="admin"
$env:ADMIN_PASSWORD="包含字母和数字的强密码"
$env:SECRET_KEY="至少32位随机字符串"
$env:COOKIE_SECURE="1"
python -m car_manager.web --host 0.0.0.0
```

如需启用模型增强的车辆信息理解，可在服务端设置：

```powershell
$env:CAR_MANAGER_AGENT_PROVIDER="openai"
$env:OPENAI_API_KEY="服务端 API Key"
$env:OPENAI_MODEL="gpt-5-mini"
python -m car_manager.web
```

未配置时系统自动使用零依赖的本地规则 Agent。模型只负责提取车辆字段，不接收门店可比价格，也不直接决定收车金额。

## 验证

```powershell
python -m unittest discover -s tests -p "test*.py"
npm --prefix frontend run typecheck
npm --prefix frontend run build
```

FastAPI 健康检查为 `/health/live` 和 `/health/ready`，OpenAPI 文档为 `/api/openapi.json`。旧版原生页面短期保留在 `/legacy` 作为迁移回退入口。

现有市场样本可重复导入，重复执行只会更新同一来源编号，不会产生重复记录：

```powershell
python -m scripts.import_market_samples
```

重建 100 辆经营模拟案例：

```powershell
python -m scripts.seed_business_demo --count 100 --reset
```

仅清除模拟经营数据：

```powershell
python -m scripts.seed_business_demo --clear-only
```

详细说明见：

- [操作文档](docs/操作文档.md)
- [测试数据说明](docs/测试数据说明.md)
- [经营模拟数据说明](docs/经营模拟数据说明.md)
- [设计文档对照清单](docs/设计文档对照清单.md)
- [多用户角色权限架构](docs/多用户角色权限架构.md)
- [框架化重构与 Agent 集成](docs/框架化重构与Agent集成说明.md)

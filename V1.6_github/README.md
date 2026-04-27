# 企业级排班系统

## 项目结构

```text
.
├── app.py
├── ui_app.py
├── scheduler_service.py
├── solver.py
├── data_loader.py
├── teams.xlsx
├── 排班统计/
├── core/
├── services/
└── ui/
```

## 模块职责

- `data_loader.py`
  - 读取人员台账、历史数据、请假表
  - 生成日期日历与模板文件
  - 统一岗位、人员类别与大队映射
- `solver.py`
  - 使用 OR-Tools CP-SAT 进行排班优化
  - 实现大队轮转、工作日/周末规则、软约束与自动放松
- `scheduler_service.py`
  - 输入校验
  - 求解 orchestration
  - 机队总负责分配
  - 统计、预警、解释与 Excel 导出
- `ui_app.py`
  - Streamlit 界面
  - 数据导入、参数设置、生成、展示、分析、解释与导出
- `app.py`
  - 应用入口

## Excel 模板说明

### 1. 人员台账

Sheet `dadui`

| 大队 | 大队长 | 副大队长_飞行 | 副大队长_地勤 | 党总支书记 |
|---|---|---|---|---|
| 二大队 | 张队长 | 李飞行,王飞行 | 赵地勤 | 周书记 |

Sheet `zhongdui`

| 大队 | 中队 | 中队长 | 副中队长 | 书记 |
|---|---|---|---|---|
| 二大队 | 1 | 张三 | 李四,王五 | 赵六 |

### 2. 历史数据

Sheet `recent_main`

| 日期 | 双流主班大队 | 天府主班大队 |
|---|---|---|
| 2026-04-28 | 二大队 | 三大队 |

Sheet `person_yearly`

| 姓名 | 年度值班次数 |
|---|---|
| 张三 | 5 |

Sheet `dq_yearly`

| 大队 | 年度主班次数 |
|---|---|
| 二大队 | 10 |

Sheet `leader_yearly`

| 姓名 | 年度机队总负责次数 |
|---|---|
| 张队长 | 6 |

### 3. 请假表

| 姓名 | 日期 |
|---|---|
| 张三 | 2026-05-03 |

## 运行方式

```bash
streamlit run app.py
```

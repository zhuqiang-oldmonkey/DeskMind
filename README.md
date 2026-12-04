# DeskMind · AI 桌面任务管家（第一阶段）

DeskMind 是一款面向 Windows 10/11 的原生桌面任务管理应用，基于 **Python 3.12 + PySide6 Widgets + SQLite + Pydantic + Loguru** 构建。

> 当前版本为**第一阶段：桌面程序基础框架**，已完成本地任务管理、桌面悬浮便签、系统托盘、本地持久化数据库以及软件监控/AI 模型的预留配置界面。暂未接入微信 PC / QQ / 钉钉 / 飞书消息监控、OCR 与 AI 消息识别。

---

## 第一阶段已实现功能

1. **现代浅色主窗口（Linear 风格）**
   - 左侧 220px 导航栏 + 顶部工作区栏（页面标题、全局搜索、提醒菜单、快捷新建任务）。
   - 7 个核心页面：`首页`、`我的任务`、`今日待办`、`便签`、`软件监控`、`AI 设置`、`系统设置`，统一采用 Lucide 线性矢量图标。
   - **首页**：顶部紧凑 4 格统计条（今日任务、待完成、已完成、已逾期）+ 今日任务与最近任务列表 + 右侧快捷新建任务、即将到期与最近动态。
2. **任务中心与今日待办（Todoist + TickTick 风格）**
   - 单行紧凑任务条目，支持圆形勾选完成、优先级旗标、动态语义化截止时间标签及鼠标悬停快捷操作（便签/编辑/删除）。
   - 支持状态分段筛选、优先级筛选、多维度排序、内联快速新建及右侧任务详情检视。
3. **桌面悬浮便签**
   - 独立无边框悬浮窗口，默认始终置顶（可动态切换）、不抢占当前输入焦点。
   - 支持鼠标左键自由拖动（自动限幅到可用屏幕内并持久化坐标）、展开/收起、多个便签同时显示。
   - 展示任务标题、优先级、截止时间（逾期高亮提醒）、创建时间、完成按钮、关闭按钮。
   - 关闭或移除便签不会删除关联任务；重新启动程序时自动恢复之前处于显示状态的便签。
4. **Windows 系统托盘**
   - 支持显示主窗口、隐藏主窗口、显示所有便签、隐藏所有便签、退出程序。
   - 点击主窗口关闭按钮默认隐藏到系统托盘，不直接退出进程。
5. **SQLite 本地数据库**
   - 自动创建并初始化 `tasks`、`sticky_notes`、`task_activities`、`app_settings` 数据表。
   - 数据默认存放在 Windows 用户本地数据目录 `%LOCALAPPDATA%\DeskMind\data\deskmind.db`（测试时可通过环境变量 `DESKMIND_DATA_DIR` 隔离）。
   - 所有 SQL 封装在 `repositories/`，UI 层不直接编写 SQL。
6. **预留设置界面**
   - 软件监控页（总开关、微信 PC、QQ、钉钉、飞书）与 AI 模型设置页（模型选择、Gemini、Ollama）及系统设置页（开机启动、便签默认置顶、关闭最小化到托盘）均已就绪，展示“未配置”状态并可本地保存占位偏好。

---

## 项目目录结构

```text
DeskMind/
├─ pyproject.toml               # 项目元信息、依赖与 Pytest 配置
├─ requirements.txt             # 依赖清单
├─ run_deskmind.ps1             # Windows PowerShell 启动脚本
├─ README.md                    # 项目说明文档
├─ src/
│  └─ deskmind/
│     ├─ __init__.py
│     ├─ main.py                # Qt 应用入口、样式加载与异常钩子
│     ├─ bootstrap.py           # 依赖组装、生命周期管理（DeskMindApp）
│     ├─ core/                  # 配置路径、Loguru 日志、Qt 事件总线、线程池工具
│     │  ├─ config.py
│     │  ├─ events.py
│     │  ├─ logger.py
│     │  └─ workers.py
│     ├─ models/                # Pydantic 数据模型
│     │  ├─ task.py
│     │  ├─ note.py
│     │  └─ settings.py
│     ├─ database/              # SQLite 表结构与连接管理
│     │  ├─ schema.py
│     │  └─ connection.py
│     ├─ repositories/          # 数据访问层（CRUD）
│     │  ├─ task_repository.py
│     │  ├─ note_repository.py
│     │  └─ settings_repository.py
│     ├─ services/              # 业务逻辑层
│     │  ├─ task_service.py
│     │  ├─ note_service.py
│     │  └─ settings_service.py
│     ├─ ui/                    # PySide6 桌面界面
│     │  ├─ main_window.py      # 主窗口、左侧导航与顶部工作区栏
│     │  ├─ note_manager.py     # 多桌面悬浮便签窗口管理器
│     │  ├─ tray.py             # Windows 系统托盘控制器
│     │  ├─ tokens.py           # 浅色/深色设计令牌与尺寸规范
│     │  ├─ theme.py            # 全局 QSS 样式生成器
│     │  ├─ icons.py            # Lucide 线性 SVG 矢量图标系统
│     │  ├─ pages/              # 7 个核心功能页面
│     │  │  ├─ dashboard_page.py
│     │  │  ├─ tasks_page.py
│     │  │  ├─ today_page.py
│     │  │  ├─ notes_page.py
│     │  │  ├─ monitor_page.py
│     │  │  ├─ ai_settings_page.py
│     │  │  └─ settings_page.py
│     │  └─ widgets/            # 通用 UI 组件
│     │     ├─ task_row.py
│     │     ├─ toggle_switch.py
│     │     ├─ empty_state.py
│     │     ├─ stat_card.py
│     │     ├─ task_dialog.py
│     │     └─ sticky_note_window.py
│     └─ utils/                 # 通用工具函数
│        └─ datetime_utils.py
└─ tests/                       # Pytest 单元测试与 UI 冒烟测试
   ├─ conftest.py
   ├─ test_database.py
   ├─ test_task_service.py
   ├─ test_note_service.py
   ├─ test_settings_service.py
   └─ test_ui_smoke.py
```

---

## 环境安装与启动

### 1. 创建虚拟环境并安装依赖（Windows PowerShell）

推荐使用 `uv`（或标准 `python -m venv`）：

```powershell
# 创建 Python 3.12 虚拟环境
uv venv --python 3.12 .venv
# 若未使用 uv，可执行：python -m venv .venv

# 安装运行与测试依赖
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
# 若使用 pip，可执行：.venv\Scripts\pip.exe install -r requirements.txt
```

### 2. 启动程序

方式一（最简便，双击一键运行）：

在资源管理器中直接双击项目根目录下的 `启动DeskMind.bat`（自动无黑框启动桌面界面；若尚未创建 `.venv` 也会自动初始化环境与依赖）。

方式二（PowerShell 启动脚本）：

```powershell
.\run_deskmind.ps1
```

方式三（直接运行模块）：

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m deskmind.main
```

### 3. 运行单元测试

```powershell
.\.venv\Scripts\pytest.exe -v
```

---

## 后续阶段规划（当前尚未实现）

- 第二阶段：授权软件窗口与消息监控（微信 PC、QQ、钉钉、飞书）、必要时的 OCR 识别、AI 任务抽取（Gemini / Ollama）、自动生成桌面便签与到期提醒通知、Windows 开机自启注册表写入。

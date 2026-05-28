# 公司客服SKILL
公司内部智能问答技能：当用户询问公司结构化数据（员工信息、项目记录、考勤数据、工时、报销、资产、客户记录等）、非结构化知识（公司制度、技术文档、会议纪要、公告、流程说明、FAQ 等）



## 目录结构

```
customer-service-skill/
├── config.yaml                     # 全局配置文件
├── skill.md                	    # skill 主文件
└── scripts/
    ├── read_only_sql.py            # 数据库读取脚本
    ├── retrieve.py                 # 知识库读取脚本
    └── skill_logging.py            # 统一日志
```



## 技术栈

| 层级        | 技术                                |
| ----------- | ----------------------------------- |
| 脚本语言    | python3.11                          |
| 数据库      | MySQL                               |
| Vibe Coding | Claude Code                         |
| LLM         | claude-opus-4-7 + DeepSeek-v4 flash |

## 

## 快速开始

### 1. 创建数据库

```SQL
        
-- 员工信息表
CREATE TABLE employees (
    employee_id VARCHAR(20) PRIMARY KEY,
    name VARCHAR(50) NOT NULL,
    department VARCHAR(50),
    level VARCHAR(20),
    hire_date DATE,
    manager_id VARCHAR(20),
    email VARCHAR(100),
    status VARCHAR(20)  -- active, on_leave, resigned
);

-- 项目记录表
CREATE TABLE projects (
    project_id VARCHAR(20) PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    lead_id VARCHAR(20),
    status VARCHAR(20),  -- planning, active, on_hold, completed
    start_date DATE,
    end_date DATE,
    budget DECIMAL(10,2),
    FOREIGN KEY (lead_id) REFERENCES employees(employee_id)
);

-- 项目成员关联表
CREATE TABLE project_members (
    project_id VARCHAR(20),
    employee_id VARCHAR(20),
    role VARCHAR(50),  -- lead, core, contributor
    join_date DATE,
    PRIMARY KEY (project_id, employee_id)
);

-- 考勤记录表
CREATE TABLE attendance (
    id INTEGER PRIMARY KEY AUTO_INCREMENT,
    employee_id VARCHAR(20),
    date DATE,
    status VARCHAR(10),  -- on_time, late, absent, on_leave
    FOREIGN KEY (employee_id) REFERENCES employees(employee_id)
);

-- 绩效考核表（2025-2026 年）
CREATE TABLE performance_reviews (
    id INTEGER PRIMARY KEY AUTO_INCREMENT,
    employee_id VARCHAR(20),
    year INTEGER,
    quarter INTEGER,  -- 1, 2, 3, 4
    kpi_score DECIMAL(5,2),  -- 0-100
    grade VARCHAR(2),  -- S, A, B, C
    FOREIGN KEY (employee_id) REFERENCES employees(employee_id)
);

-- 开放字段表
CREATE TABLE `mysql_table_connfig` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `table_name` varchar(50) COLLATE utf8mb4_unicode_ci NOT NULL COMMENT '表名',
  `field_name` varchar(50) COLLATE utf8mb4_unicode_ci NOT NULL COMMENT '字段名',
  `field_type` varchar(50) COLLATE utf8mb4_unicode_ci NOT NULL COMMENT '字段类型',
  `role_rule` tinyint(1) DEFAULT '0' COMMENT '角色权限',
  `rec_flag` tinyint(1) DEFAULT '1' COMMENT '有效标识',
  `table_name_comment` varchar(100) COLLATE utf8mb4_unicode_ci DEFAULT NULL COMMENT '表名注释',
  `field_name_comment` varchar(100) COLLATE utf8mb4_unicode_ci DEFAULT NULL COMMENT '字段名注释',
  PRIMARY KEY (`id`)
) ENGINE=InnoDB AUTO_INCREMENT=30 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 索引
CREATE INDEX idx_emp_dept ON employees(department);
CREATE INDEX idx_emp_manager ON employees(manager_id);
CREATE INDEX idx_att_date ON attendance(date);
CREATE INDEX idx_att_emp ON attendance(employee_id);
CREATE INDEX idx_proj_status ON projects(status);
CREATE INDEX idx_perf_emp ON performance_reviews(employee_id);
```



### 2. 创建数据

```sql
-- 员工数据（10 人）
INSERT INTO employees VALUES
('EMP-000', 'CEO', '管理层', 'P10', '2020-01-01', NULL, 'ceo@company.com', 'active'),
('EMP-001', '张三', '研发部', 'P6', '2023-06-15', 'EMP-000', 'zhangsan@company.com', 'active'),
('EMP-002', '李四', '研发部', 'P7', '2022-03-01', 'EMP-000', 'lisi@company.com', 'active'),
('EMP-003', '王五', '产品部', 'P5', '2024-01-10', 'EMP-004', 'wangwu@company.com', 'active'),
('EMP-004', '赵六', '产品部', 'P6', '2021-09-20', 'EMP-000', 'zhaoliu@company.com', 'active'),
('EMP-005', '钱七', '研发部', 'P5', '2025-02-01', 'EMP-002', 'qianqi@company.com', 'active'),
('EMP-006', '孙八', '市场部', 'P6', '2023-03-15', 'EMP-000', 'sunba@company.com', 'active'),
('EMP-007', '周九', '研发部', 'P7', '2021-06-01', 'EMP-000', 'zhoujiu@company.com', 'active'),
('EMP-008', '吴十', '产品部', 'P4', '2025-07-01', 'EMP-004', 'wushi@company.com', 'active'),
('EMP-009', '离职员工', '研发部', 'P5', '2022-01-01', 'EMP-002', 'left@company.com', 'resigned');

-- 项目数据（5 个项目）
INSERT INTO projects VALUES
('PRJ-001', 'ReMe 记忆框架', 'EMP-001', 'active', '2026-01-01', NULL, 500000),
('PRJ-002', '智能问答系统', 'EMP-002', 'planning', '2026-03-01', NULL, 300000),
('PRJ-003', '移动端 App', 'EMP-007', 'active', '2025-06-01', '2026-06-01', 800000),
('PRJ-004', '数据分析平台', 'EMP-001', 'completed', '2025-01-01', '2025-12-31', 400000),
('PRJ-005', '官网改版', 'EMP-006', 'on_hold', '2026-02-01', NULL, 150000);

-- 项目成员（12 条记录）
INSERT INTO project_members VALUES
('PRJ-001', 'EMP-001', 'lead', '2026-01-01'),
('PRJ-001', 'EMP-002', 'core', '2026-01-15'),
('PRJ-001', 'EMP-005', 'contributor', '2026-02-01'),
('PRJ-002', 'EMP-002', 'lead', '2026-03-01'),
('PRJ-002', 'EMP-001', 'core', '2026-03-01'),
('PRJ-003', 'EMP-007', 'lead', '2025-06-01'),
('PRJ-003', 'EMP-001', 'contributor', '2025-08-01'),
('PRJ-004', 'EMP-001', 'lead', '2025-01-01'),
('PRJ-004', 'EMP-002', 'core', '2025-01-01'),
('PRJ-004', 'EMP-005', 'contributor', '2025-03-01'),
('PRJ-005', 'EMP-006', 'lead', '2026-02-01'),
('PRJ-005', 'EMP-003', 'core', '2026-02-15');

-- 考勤数据（2026 年 2 月，每人 20 条）
-- 张三：迟到 2 次（2/4, 2/9）
-- 王五：迟到 5 次（2/2, 2/3, 2/5, 2/9, 2/12）

-- 绩效考核数据
INSERT INTO performance_reviews (employee_id, year, quarter, kpi_score, grade) VALUES
-- 张三（P6，2025 年全年）
('EMP-001', 2025, 1, 88, 'A'),
('EMP-001', 2025, 2, 92, 'A'),
('EMP-001', 2025, 3, 87, 'A'),
('EMP-001', 2025, 4, 90, 'A'),
-- 李四（P7，2025 年全年）
('EMP-002', 2025, 1, 95, 'S'),
('EMP-002', 2025, 2, 93, 'S'),
('EMP-002', 2025, 3, 91, 'A'),
('EMP-002', 2025, 4, 94, 'S'),
-- 王五（P5，2025 年 Q3 开始）
('EMP-003', 2025, 3, 78, 'B'),
('EMP-003', 2025, 4, 82, 'B'),
-- 赵六
('EMP-004', 2025, 1, 89, 'A'),
('EMP-004', 2025, 2, 87, 'A'),
('EMP-004', 2025, 3, 91, 'A'),
('EMP-004', 2025, 4, 88, 'A'),
-- 钱七（2025 年 Q2 开始）
('EMP-005', 2025, 2, 85, 'A'),
('EMP-005', 2025, 3, 83, 'B'),
('EMP-005', 2025, 4, 86, 'A');

INSERT INTO mysql_table_connfig (id, table_name, field_name, field_type, role_rule, rec_flag, table_name_comment, field_name_comment) VALUES
(1, 'employees', 'employee_id', 'VARCHAR', 1, 1, '员工信息表', '员工ID'),
(2, 'employees', 'name', 'VARCHAR', 0, 1, '员工信息表', '员工姓名'),
(3, 'employees', 'department', 'VARCHAR', 0, 1, '员工信息表', '员工部门'),
(4, 'employees', 'level', 'VARCHAR', 0, 1, '员工信息表', '员工职级'),
(5, 'employees', 'hire_date', 'DATE', 0, 1, '员工信息表', '员工入职时间'),
(6, 'employees', 'manager_id', 'VARCHAR', 1, 1, '员工信息表', '员工项目关联关系ID'),
(7, 'employees', 'email', 'VARCHAR', 0, 1, '员工信息表', '员工邮箱'),
(8, 'employees', 'status', 'VARCHAR', 0, 1, '员工信息表', '员工在职状态'),
(9, 'projects', 'project_id', 'VARCHAR', 1, 1, '项目记录表', '项目ID'),
(10, 'projects', 'name', 'VARCHAR', 0, 1, '项目记录表', '项目名称'),
(11, 'projects', 'lead_id', 'VARCHAR', 0, 1, '项目记录表', '项目负责人关联ID'),
(12, 'projects', 'status', 'VARCHAR', 0, 1, '项目记录表', '项目状态'),
(13, 'projects', 'start_date', 'DATE', 0, 1, '项目记录表', '项目开始时间'),
(14, 'projects', 'end_date', 'DATE', 0, 1, '项目记录表', '项目结束时间'),
(15, 'projects', 'budget', 'VARCHAR', 0, 1, '项目记录表', '项目预算'),
(16, 'project_members', 'project_id', 'VARCHAR', 1, 1, '项目成员关联表', '关联ID'),
(17, 'project_members', 'employee_id', 'VARCHAR', 0, 1, '项目成员关联表', '员工关联ID'),
(18, 'project_members', 'role', 'VARCHAR', 0, 1, '项目成员关联表', '员工角色'),
(19, 'project_members', 'join_date', 'DATE', 0, 1, '项目成员关联表', '员工加入时间'),
(20, 'attendance', 'id', 'VARCHAR', 1, 1, '员工考勤表', '考勤表ID'),
(21, 'attendance', 'employee_id', 'VARCHAR', 0, 1, '员工考勤表', '员工关联ID'),
(22, 'attendance', 'date', 'DATE', 0, 1, '员工考勤表', '打卡时间'),
(23, 'attendance', 'status', 'VARCHAR', 0, 1, '员工考勤表', '考勤状态'),
(24, 'performance_reviews', 'id', 'VARCHAR', 1, 1, '考核绩效表', '绩效ID'),
(25, 'performance_reviews', 'employee_id', 'VARCHAR', 0, 1, '考核绩效表', '员工关联ID'),
(26, 'performance_reviews', 'year', 'INTEGER', 0, 1, '考核绩效表', '员工绩效年份'),
(27, 'performance_reviews', 'quarter', 'INTEGER', 0, 1, '考核绩效表', '员工绩效季度'),
(28, 'performance_reviews', 'kpi_score', 'INTEGER', 0, 1, '考核绩效表', '员工绩效评分'),
(29, 'performance_reviews', 'grade', 'INTEGER', 0, 1, '考核绩效表', '员工绩效等级');
```



### 3. 配置数据库和知识库

```yml
database:
  # Supported directly: sqlite. Other databases require SQLAlchemy and a matching driver.
  # type: sqlite
  # path: ./company.db

  type: mysql
  username: xx
  password: xxx
  url: jdbc:mysql://xx.xx.xx.xx:3306/tableName

query:
  max_rows: 100

knowledge_base:
  path: D:xx
```



### 4.将skill添加到.claude/skills/



### 5.（可选）应为 claude code 有较高的安全检测机制，对于执行脚本等命令需要请求用户权限，如果直接看结果请将mode设置为auto mode

```shell
claude --enable-auto-mode
```

### 

### 6.加载技能，测试效果

```
/customer-service-skill
```



## 功能介绍

本技能用于帮助 Agent 处理公司内部问答：先判断问题需要查询哪类信息，再生成合适的查询计划，最后把结构化数据和非结构化知识整合成可直接回复员工的答案。

### 日志

记录每一次调用数据库生成的 SQL 或者 知识库检索调用参数 以及时间等信息，使用 JSON 格式存储，方便后续数据分析和优化

### 知识库检索

采用的全局 bm25 检索本地文档（有条件可以搭建向量数据库）

### 数据库查询

生成查询 SQL 之前查询对应的字段表，后续添加用户权限可以直接根据字段表进行控制（简单的权限控制），后续加表拓展可以直接通过字段表对应查询
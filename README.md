# cron-runner

**你的定时任务跟代码一起管，换服务器 git clone 就恢复。**

---

## 痛点

crontab 四个问题，用过的人都懂：

```bash
$ crontab -e
# 这行是干嘛的来着？两个月前写的，不记得了
# 这个脚本跑成功了吗？不知道，cron 不发通知
# 换服务器？重新 crontab -e 一条条搬
# 凌晨三点挂了？没人知道，第二天才发现数据没更新
```

**cron-runner 解决的就是这个**——把定时任务从 `crontab -e` 的黑暗里拉出来，跟你的代码一起版本管理。

---

## 它能干什么

| 能力 | 说明 |
|------|------|
| **YAML 配置** | 任务写在 `tasks.yaml` 里，`git push` 就备份 |
| **执行记录** | 每次都记到 SQLite——什么时候跑的、成功还是失败、输出是什么 |
| **自动重试** | 失败了自动重试 1-3 次，指数退避，不用半夜爬起来手动跑 |
| **换服务器恢复** | `git clone` 下来直接跑，配置和数据都在 |
| **零依赖** | Python 标准库就够了。装了 PyYAML 就用 YAML，没装就用 JSON |

---

## Quick Start

```bash
git clone https://github.com/clawd-opc/cron-runner.git
cd cron-runner
python3 -m venv venv && source venv/bin/activate
pip install -e .

# 跑个 demo 看看效果
python3 examples/demo.py
```

---

## 10 秒上手

### 1. 写配置文件

```yaml
# tasks.yaml
tasks:
  - name: backup-db
    schedule: "0 2 * * *"           # 每天凌晨2点
    command: pg_dump mydb > /backups/db.sql
    retries: 3                       # 失败重试3次
    timeout: 300                     # 超过5分钟就杀掉

  - name: clean-tmp
    schedule: "@every 1h"            # 每小时一次
    command: find /tmp -mtime +7 -delete

  - name: health-check
    schedule: "0,5,10,15,20,25,30,35,40,45,50,55 * * * *"  # 每5分钟（逗号枚举）
    command: curl -f http://localhost:8000/health
```

### 2. 代码里用

```python
from cron_runner import CronRunner

runner = CronRunner("tasks.yaml")

# 跑一次（测试用）
runner.run_once()

# 查看最近执行记录
for row in runner.show_log():
    print(f"{row['task']}: {row['status']}")

# 启动调度器（会阻塞，按 cron 表达式定时执行）
runner.start()
```

### 3. 命令行也可以

```python
python3 -c "
from cron_runner import CronRunner
r = CronRunner('tasks.yaml')
for row in r.show_log(limit=5):
    print(row['task'], row['status'])
"
```

---

## 设计选择

| 选择 | 原因 |
|------|------|
| **SQLite 不是文件日志** | 能查——"最近失败的5条""backup-db 过去一周成功率" |
| **shell=True** | cron 本来就是跑 shell 命令的。如果你要跑 Python，命令写 `python3 /path/to/script.py` |
| **schedule 为空 = 手动** | 不填 schedule 的任务不会定时跑，但可以 `run_one()` 手动触发 |
| **不实现 cron 语法 100%** | 支持标准 5 字段 + @every 就够了，不做 `/` 步进和月份名缩写 |

---

## 不放什么

- ❌ 不发邮件/飞书通知（你可以用 `command: curl ...` 调 webhook）
- ❌ 不是分布式调度（单机工具，不替代 Airflow/Celery）
- ❌ 不限制并行执行（同一任务不会重复触发，但不同任务可以同时跑）
- ❌ 没有 Web UI（UNIX 哲学：做好一件事）

---

**刃家** — 代码在哪，任务就在哪。

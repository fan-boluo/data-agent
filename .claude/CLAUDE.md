数据分析智能体项目

# 代码规范
1. 代码中关键点带中文注释，注释只说明当前设计，简明扼要

2. 测试：
常用/需反复修改验证的功能测试固化成脚本再执行，小修改/单次测试不要写测试脚本.
每个模块对应一个测试文件夹，子文件夹名与子包名相同，文件内容为测试代码。

# 项目结构
python虚拟环境所在位置: .venv\Scripts\python.exe

可配置为参数的添加到对应配置文件及配置类中：
1 .env: 项目配置文件，shared/config/config.py
2 config.json: 智能体配置文件， backend/src/ai_service/utils/config.py
3 shared/constants.py  项目常量

表结构、初始化数据sql文件：init/*.sql
日志:logs/app.log

测试文件：backend/tests/下

# 提交
永远不要commit我本地的master分支

# 复现和数据边界

沿用5Hz纵向确定性生成环境，输入只含公开仿真和默认公共知识库。适配环境constant/brake_recover，冻结评价pulse；每环境300帧。没有读取未来程序作为模型观测。源时钟在IO期间暂停，不称实时车辆控制。

开发采样种子：ResponsiveGPT|G6|representative-cloud-development-v1|20261109。目标为W0三坐标全区间，初态为已冻结候选池相同输入包络。不同命名空间并做目标向量/程序＋初态规范化排重。只拒绝重叠，禁止根据碰撞、可行性、偏好得分筛选。开发输入中的user名称不是独立性依据。

原生请求：PRIMARY_MODEL=gpt-5.2，OpenAI兼容通道，temperature/seed按已有gpt-5适配器不发送，输出2048，timeout45秒，fallback=None/max_retries=0。返回模型必须精确为gpt-5.2；非完整文本、缺usage、错误模型均保存原始响应并拒绝使用。embedding仍是现有本地Ollama模型，摘要在实际执行前通过本地/api/tags校验。

凭据仅在内存加载，不入manifest、报告或模型提示。实际配置优先级是process environment > config/accounts.local.json > .env。公开绑定检查模型/端点/embedding及摘要；每次prepared/dispatch_started再检查源代码和绑定。

本包真实运行只准备草案，未创建实际authorization.json、requests.sqlite或调用模型。测试授权和SDK/HTTP替身仅在临时目录使用，网络受阻；原始证据明确标为fixture，不能用作真实模型、偏好效果或科学泛化证据。

命令、Python/硬件、完整源码身份、旧279文件边界以及历史19个只读bundle核验分别见commands.jsonl、environment.json、source-boundary-review.json和immutable-inputs.json。

实际准备命令为 prepare_proposal.py：将公开采样命名空间显式赋给准备器，再执行同一prepare/validator，无函数/门禁替换。原因是最初两轮夹具曾使用默认开发命名空间。已从未变的确定性生成器重建当时声明输入，并与原冻结胶囊的context图逐项核对；原完整run目录未保存，这些文件明确是暴露登记，不能冒充原始运行。之后夹具改用engineering-fixtures-only命名空间，当前真实开发采用第三个独立命名空间；输入已封存，无结果/可行性筛样。

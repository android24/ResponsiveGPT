# 900帧开发入口配置

此入口独立于原300帧pilot：scripts/run_g6_cloud_development.py。原CLI/配置和pilot硬边界原样保留。使用项目已有/opt/anaconda3/bin/python；系统Python3.9不能导入既有联合类型注解。

.env沿用以下位置，不需要填写新的key或复制旧私密配置：PRIMARY_MODEL、JIEKOU_API_KEY/JIEKOU_BASE_URL、OLLAMA_EMBED_MODEL/OLLAMA_BASE_URL/OLLAMA_EMBED_DIGEST。CHEAP_MODEL和FALLBACK_MODEL不被此研究入口使用。公有settings与开发草案绑定；换模型、提供方、embedding或代码必须重新准备/审查，不能挪用原授权。

无调用检查：

```sh
/opt/anaconda3/bin/python scripts/run_g6_cloud_development.py check --plan docs/plans/20261109_g6_cloud_development_v1/development-plan.json
```

三个后续动作分开：prepare只生成草案；authorize需要用户明确同意本草案完整预算及SHA后才记录批准；execute读取该授权后才会校验本地embedding、启动真实SDK。当前未执行authorize/execute。

收到本草案的明确用户批准后，由实施者把批准原文和准确SHA传给authorize的--approval-text和--approved-plan-sha256，再运行execute。run-slot为父批次的内部入口：需要父批次和独占slot标记，不能承接旧pilot、旧UNKNOWN或重试已有run。授权创建也不自动运行。

每次快/慢/本地embedding以及失败请求都进入同一槽位requests.sqlite。10个不可重复槽位的预算上限相加即整批上限，且最多一个槽位同时运行；预算不在600/300分界重置。父监督进程另有整批与单槽墙钟watchdog，终止整个受控进程组。执行进程最多快＋慢两个，另有父监督器/系统multiprocessing资源跟踪器。

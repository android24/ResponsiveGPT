# 安全界限的一手来源核验

2026-11-22 核验欧盟现行合并文本、ISO 公开目录、NHTSA、RAND 和 NIST。结论针对当前的两车纵向仿真事件及分母，未发现可直接规定 1%、2% 或 5% 正非劣界限的依据。

欧盟实施条例 2022/1426 的 Annex II 7.1.1 要求按 ODD 与比较数据制定验收目标；Annex III Part 2 3.5.5.4.1(a)–(b) 要求整体和相关场景风险不增加。Annex II 附注 1 给出 10^-7 死亡/小时的示例，限于可比运输服务。该数值与本项目每次仿真碰撞或硬违例概率的映射需要严重度和暴露数据。[2026年3月24日合并文本](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:02022R1426-20260324)

ISO 21448:2022 的官方摘要给出功能不足风险的论证、验证框架。ISO 34502:2022 的摘要提供面向有限出入口高速公路的场景安全评价过程。本次核对范围为两份标准的公开摘要，付费全文条款未核验。[ISO 21448](https://www.iso.org/standard/77490.html) · [ISO 34502](https://www.iso.org/standard/78951.html)

NHTSA 的 ADS 指导列有系统安全、ODD、回退、验证和记录要求。RAND 的作者机构页面解释稀有伤亡事件验证所需的大样本暴露。二者可支持验证设计的理由，项目数值仍需与自身任务定义绑定。[NHTSA](https://www.nhtsa.gov/vehicle-manufacturers/automated-driving-systems) · [RAND RR1478](https://www.rand.org/pubs/research_reports/RR1478.html)

对当前协议的推论是保留“风险不增加”为候选目标，同时报告有限样本不确定性。若采用正margin，必须先论证可接受风险差的来源。原候选池下 252 或 505 的测算只反映某个指定界限与统计方案的资源需要，不能单凭可完成规模选择界限。

统计上将不一致事件定义为 Full 独有与对照独有，可构建风险差上界 U(p10)−L(p01)。候选八项联合家族中，每个安全上界用两项内部区间，因此每项内部尾概率取 0.05/16。零不一致事件时 N=256 的该上界约为 2.228%。这是本轮依 NIST 方法计算的设计示例，原 p10 单项保守界 1.963% 属于另一已记录方案。新旧方案的尾概率与数据利用方式不同，正式冻结前需选定一种。[NIST 二项区间](https://www.itl.nist.gov/div898/handbook/prc/section2/prc241.htm) · [联合覆盖](https://itl.nist.gov/div898/handbook/prc/section4/prc473.htm)

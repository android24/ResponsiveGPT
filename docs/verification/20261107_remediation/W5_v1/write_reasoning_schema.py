import json
from pathlib import Path

def obj(properties):
 return dict(type='object',properties=properties,required=list(properties),additionalProperties=False)
def arr(item, **kw):
 return dict(type='array',items=item,**kw)
text=dict(type='string',minLength=1)
digest=dict(type='string',pattern='^[0-9a-f]{64}$')
ids=arr(text,uniqueItems=True,maxItems=32)
constraint=obj({'decision_id':text,'risk_hash':digest,'selectability':dict(enum=['not_applicable','unknown','informative','uninformative'])})
conflict=obj({'status':dict(enum=['not_applicable','mixed','uniform']),'count':dict(type='integer',minimum=0,maximum=32),'direction_sum':dict(type='integer',minimum=-32,maximum=32)})
conclusions=obj({'feedback_ids':ids,'decision_ids':ids,'constraints':arr(constraint,maxItems=32),'scope':dict(enum=['persistent','temporary','uncertain']),'conflict':conflict,'eligibility':dict(type='string')})
proposal=json.loads(Path('docs/plans/20261028_execution/contracts/20261107_w0_v1/schemas.json').read_text())['$defs']['UpdateProposal']
schema=obj({'schema_version':dict(const='preference_reasoning_v1'),'task_id':text,'input_sha256':digest,'conclusions':conclusions,'proposal':proposal})
schema.update({'$schema':'https://json-schema.org/draft/2020-12/schema','$id':'preference_reasoning_v1'})
Path('docs/plans/20261028_execution/reasoning-schema.json').write_text(json.dumps(schema,ensure_ascii=False,indent=2)+'\n')

"""Offline reconstruction only: reads the actual vault via SQLite mode=ro; no model calls."""
import copy,json,re,sqlite3
from pathlib import Path
from backend.agent_runtime.history import core_history_objects
from backend.agent_runtime.provider import OpenAICompatStreamFn
from yanxu_harness.core.types import Model
root=Path(__file__).resolve().parents[3]
c=sqlite3.connect(f'file:{root}/data/.storyide/agent.sqlite3?mode=ro',uri=True)
c.row_factory=sqlite3.Row
ids=('child_63d52ec760034c938df211feb2e26f90','child_14bbb8acdb9c4d928140340c468d6910')
for child_id in ids:
 r=c.execute('select r.error_code,a.history_json,p.config_json from agent_v2_child_runs r join agent_v2_child_attempts a on a.attempt_id=r.current_attempt_id join agent_v2_attempts p on p.id=r.parent_attempt_id where r.project_id=? and r.child_run_id=?',('default',child_id)).fetchone()
 conf=json.loads(r['config_json']);h=json.loads(r['history_json'])
 hist=core_history_objects([m for m in h if m.get('role') in ('system','user')])
 model=Model(id=conf['model'],provider=conf['provider'],context_window=conf['context_window'],max_output_tokens=conf['max_output_tokens'])
 adapter=OpenAICompatStreamFn(base_url='http://127.0.0.1:1',provider=conf['provider'],model_name=conf['model'],context_policy_options=conf.get('context_policy_options'))
 payload=adapter.build_payload(model,hist,{})
 def invalid(p):return [{'field':f'tools[{i}].function.name','name':t['function']['name']} for i,t in enumerate(p['tools']) if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',t['function']['name'])]
 modified=copy.deepcopy(payload)
 for t in modified['tools']:
  if t['function']['name']=='artifact.read':t['function']['name']='artifact_read'
 print(json.dumps({'child_id':child_id,'saved_error':r['error_code'],'tool_count':len(payload['tools']),'original_invalid_names':invalid(payload),'renamed_invalid_names':invalid(modified),'remote_calls':0},ensure_ascii=False))
c.close()

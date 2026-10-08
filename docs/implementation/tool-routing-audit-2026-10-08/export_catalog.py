import ast, hashlib, json, math, subprocess, sys, unicodedata
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
sys.stdout.reconfigure(encoding="utf-8")
root = Path.cwd().resolve()
out = Path(sys.argv[1])
label = sys.argv[2]
from backend.agent_tool_registry import build_story_tool_catalog
from backend.agent_tools import AgentToolRegistry
from backend.agent_runtime.extensions import extension_of
def never_execute(*args, **kwargs):
    raise RuntimeError("inventory-only: handlers must not execute")
definitions = build_story_tool_catalog(defaultdict(lambda: never_execute))
registry = AgentToolRegistry(list(definitions))
tree = ast.parse((root / "backend/context_builder.py").read_text(encoding="utf-8"))
nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in {"_text", "estimate_context_tokens"}]
ns = {"Any": object, "math": math, "unicodedata": unicodedata}
exec(compile(ast.Module(body=nodes, type_ignores=[]), "<existing-estimator>", "exec"), ns)
def measure(items):
    wire = [{"type":"function","function":{"name":d.name,"description":d.description,"parameters":d.args_model.model_json_schema()}} for d in items]
    payload = json.dumps(wire, ensure_ascii=False, separators=(",", ":"))
    return {"count":len(items),"utf8_bytes":len(payload.encode("utf-8")),"estimated_tokens":ns["estimate_context_tokens"](payload)}
modes = {}
names_by_mode = {}
for mode in ("ask","auto","full"):
    visible = registry.visible_definitions(SimpleNamespace(authorization_mode=mode))
    novel = [d for d in visible if extension_of(d) and extension_of(d).name == "novel"]
    modes[mode] = {"visible":measure(visible),"novel":measure(novel),"run_bash_visible":any(d.name=="run_bash" for d in visible)}
    names_by_mode[mode] = [d.name for d in visible]
rows = []
for d in definitions:
    ext = extension_of(d)
    rows.append({"name":d.name,"category":d.category,"extension":ext.name if ext else None,"access":d.access,"model_visible":d.model_visible,"legacy":d.legacy,"requires_approval":d.requires_approval,"auto_commit_on_approval":d.auto_commit_on_approval,"sequential":d.sequential,"risk_level":d.risk_level,"description":d.description,"parameters":d.args_model.model_json_schema()})
source_hashes = {rel:hashlib.sha256((root/rel).read_bytes()).hexdigest() for rel in ("backend/agent_tool_registry.py","backend/agent_tool_schemas.py","backend/agent_tools.py","backend/agent_runtime/extensions.py")}
def git(*args):
    return subprocess.run(["git",*args],check=True,capture_output=True,encoding="utf-8").stdout.strip()
report = {"label":label,"root":str(root),"head":git("rev-parse","HEAD"),"branch":git("branch","--show-current"),"registered_count":len(rows),"legacy_count":sum(d.legacy for d in definitions),"run_bash_registered":any(d.name=="run_bash" for d in definitions),"modes":modes,"names_by_mode":names_by_mode,"source_sha256":source_hashes,"definitions":rows,"measurement":"compact OpenAI function JSON; existing estimate_context_tokens; no handlers invoked, no app startup, no DB"}
out.mkdir(parents=True,exist_ok=True)
(out/(label+".json")).write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
print(json.dumps({k:report[k] for k in ("label","root","head","registered_count","legacy_count","run_bash_registered","modes")},ensure_ascii=False))

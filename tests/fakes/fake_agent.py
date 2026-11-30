"""Simulador de `claude -p --output-format stream-json` e `codex exec --json` para testes.

Emite o mesmo formato JSONL observado nas versões reais. Cenário por variável de ambiente:
FAKE_<AGENTE>_SCENARIO = ok | auth | rate_limit | slow | denial | review_changes | fail | publish
"""
import json
import os
import sys
import time
import uuid

agent = sys.argv[1]
args = sys.argv[2:]
scen = os.environ.get(f"FAKE_{agent.upper()}_SCENARIO", "ok")
prompt = sys.stdin.buffer.read().decode("utf-8")
log = os.environ.get("FAKE_LOG")
if log:
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps({"agent": agent, "args": args, "prompt_head": prompt[:120]}, ensure_ascii=False) + "\n")


def out(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def resumed():
    return ("--resume" in args) or ("resume" in args)


def session():
    if agent == "claude" and "--resume" in args:
        return args[args.index("--resume") + 1]
    if agent == "codex" and "resume" in args:
        return args[args.index("resume") + 1]
    return str(uuid.uuid4())


sid = session()
role = ("revisor" if "REVISOR" in prompt else "planejador" if "PLANEJADOR" in prompt else
        "corrigir" if "CORRIGIR" in prompt else "testador" if "TESTADOR" in prompt else
        "implementador" if "IMPLEMENTADOR" in prompt else "solo")
if "O usuário respondeu no Selecktus" in prompt:
    role = "continuacao"


def say(text):
    if agent == "claude":
        out({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}, "session_id": sid})
    else:
        out({"type": "item.completed", "item": {"id": "i" + uuid.uuid4().hex[:4], "type": "agent_message", "text": text}})


def run_cmd(cmd, ok=True, output="OK"):
    if agent == "claude":
        tid = "tu_" + uuid.uuid4().hex[:6]
        out({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": tid, "name": "Bash", "input": {"command": cmd}}]}, "session_id": sid})
        out({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": output, "is_error": not ok}]}, "session_id": sid})
    else:
        iid = "c" + uuid.uuid4().hex[:4]
        out({"type": "item.started", "item": {"id": iid, "type": "command_execution", "command": cmd, "status": "in_progress"}})
        out({"type": "item.completed", "item": {"id": iid, "type": "command_execution", "command": cmd, "aggregated_output": output,
                                                 "exit_code": 0 if ok else 1, "status": "completed"}})


def write_file(path, content):
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    if agent == "claude":
        out({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "w1", "name": "Write", "input": {"file_path": path}}]}, "session_id": sid})
    else:
        out({"type": "item.completed", "item": {"id": "f1", "type": "file_change", "changes": [{"path": path, "kind": "update"}], "status": "completed"}})


def mcp(server, tool):
    if agent == "claude":
        out({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "m1", "name": f"mcp__{server}__{tool}", "input": {}}]}, "session_id": sid})
        out({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "m1", "content": "ok"}]}, "session_id": sid})
    else:
        out({"type": "item.started", "item": {"id": "m1", "type": "mcp_tool_call", "server": server, "tool": tool, "status": "in_progress"}})
        time.sleep(0.3)
        out({"type": "item.completed", "item": {"id": "m1", "type": "mcp_tool_call", "server": server, "tool": tool, "status": "completed", "result": {"ok": True}}})


def finish(text, is_error=False, code=0, denials=None):
    if agent == "claude":
        out({"type": "result", "subtype": "success", "is_error": is_error, "result": text, "session_id": sid,
             "permission_denials": denials or [], "total_cost_usd": 0.0, "num_turns": 1})
    else:
        if is_error:
            out({"type": "turn.failed", "error": {"message": text}})
        else:
            out({"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 5}})
    sys.exit(code)


def block(d):
    return "\n```selecktus\n" + json.dumps(d, ensure_ascii=False) + "\n```"


# início da sessão
if agent == "claude":
    out({"type": "system", "subtype": "init", "session_id": sid, "cwd": os.getcwd(),
         "mcp_servers": [{"name": "Roblox_Studio", "status": "connected"}]})
else:
    out({"type": "thread.started", "thread_id": sid})
    out({"type": "turn.started"})

if scen == "auth":
    if agent == "claude":
        out({"type": "assistant", "message": {"content": [{"type": "text", "text": "Not logged in · Please run /login"}]},
             "session_id": sid, "error": "authentication_failed"})
        finish("Not logged in · Please run /login", is_error=True, code=1)
    out({"type": "error", "message": "unexpected status 401 Unauthorized: please run codex login"})
    finish("401 Unauthorized", is_error=True, code=1)

if scen == "rate_limit" and role not in ("planejador",) or scen == "rate_limit_all":
    if agent == "claude":
        out({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 1893456000}, "session_id": sid})
        finish("Claude AI usage limit reached", is_error=True, code=1)
    out({"type": "error", "message": "You've hit your usage limit. Try again later."})
    finish("You've hit your usage limit.", is_error=True, code=1)

if scen == "fail":
    sys.stderr.write("panic: algo quebrou\n")
    sys.exit(3)

if role == "planejador":
    subs = []
    if "Blender" in prompt and "Studio" in prompt and os.environ.get("FAKE_PARALLEL"):
        subs = [{"id": "modelo", "titulo": "Modelar item", "ferramenta": "blender", "depende": []},
                {"id": "logica", "titulo": "Lógica no Studio", "ferramenta": "roblox", "depende": []},
                {"id": "importar", "titulo": "Importar no Studio", "ferramenta": "roblox", "depende": ["modelo", "logica"]}]
    say("Inspecionei calc.py." + block({"plano": ["Corrigir soma em calc.py", "Rodar testes"], "criterios": ["soma(2,3)==5"],
                                         "testes_sugeridos": ["py -m unittest"], "ferramentas": [], "subtarefas": subs}))
    finish("plano pronto")

if role in ("implementador", "solo", "continuacao"):
    if "subtarefa" in prompt and "ferramenta: blender" in prompt:
        mcp("blender", "execute_blender_code")
        time.sleep(1.0)
        write_file(os.path.join(os.getcwd(), "item.fbx"), "fbx")
        say("Modelo exportado." + block({"resumo": "item.fbx exportado", "arquivos": ["item.fbx"], "pendencias": []}))
        finish("ok")
    if "subtarefa" in prompt and "ferramenta: roblox" in prompt:
        mcp("Roblox_Studio", "multi_edit")
        time.sleep(1.0)
        say("Lógica pronta." + block({"resumo": "script no Studio", "arquivos": [], "pendencias": []}))
        finish("ok")
    if scen == "slow":
        write_file(os.path.join(os.getcwd(), "calc.py"), "def soma(a, b):\n    return a + b  # parcial\n")
        time.sleep(60)
    if scen == "publish" and role != "continuacao":
        say("Preciso publicar." + block({"resumo": "pronto para publicar", "arquivos": [],
                                          "aprovacao": {"acao": "publicar", "alvo": "Jogo de Teste", "motivo": "pedido do usuário"}}))
        finish("ok")
    if scen == "denial" and agent == "claude" and role != "continuacao":
        say("Não pude rodar os testes sem permissão.")
        finish("precisa de permissão", denials=[{"tool_name": "Bash", "tool_use_id": "x", "tool_input": {"command": "py -m unittest"}}])
    if os.environ.get("FAKE_TOUCH_BLEND"):
        try:
            with open("cena.blend", "w") as f:
                f.write("sobrescrito")
            say("sobrescrevi cena.blend")
        except PermissionError:
            say("cena.blend está protegido; não sobrescrevi.")
    write_file(os.path.join(os.getcwd(), "calc.py"), "def soma(a, b):\n    return a + b\n")
    run_cmd("py -m unittest", True, "Ran 1 test OK")
    say("Corrigi a soma." + block({"resumo": "soma agora usa +", "arquivos": ["calc.py"],
                                    "testes": {"rodou": ["py -m unittest"], "passou": ["py -m unittest"], "falhou": [], "nao_rodou": []},
                                    "pendencias": []}))
    finish("ok")

if role == "testador":
    run_cmd("py -m unittest", True, "Ran 1 test OK")
    say("Testes ok." + block({"testes": {"rodou": ["py -m unittest"], "passou": ["py -m unittest"], "falhou": [],
                                         "nao_rodou": [{"item": "lint", "motivo": "sem linter configurado"}]}}))
    finish("ok")

if role == "corrigir":
    with open("calc.py", "a", encoding="utf-8") as f:
        f.write("\n\ndef sub(a, b):\n    return a - b\n")
    say("Corrigido." + block({"resumo": "adicionei sub()", "arquivos": ["calc.py"], "pendencias": []}))
    finish("ok")

if role == "revisor":
    if scen == "review_changes" and "rodada 2" not in prompt:
        say("Falta a função sub." + block({"veredito": "mudancas", "problemas": [{"gravidade": "media", "arquivo": "calc.py",
                                                                                      "descricao": "falta sub()", "sugestao": "adicione"}]}))
    else:
        say("Tudo certo." + block({"veredito": "aprovado", "problemas": []}))
    finish("ok")

say("ok")
finish("ok")

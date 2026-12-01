"""Prompts em PT-BR para cada etapa. O app controla o contexto que cada agente recebe."""
from __future__ import annotations

import json

from .clis import AGENT_LABEL

REGRAS = """Regras do Selecktus (obrigatórias):
- Trabalhe somente na pasta do projeto atual.
- NÃO publique o jogo Roblox e NÃO sobrescreva arquivos de cena existentes (.blend, .rbxl, .rbxlx). Arquivos de cena
  existentes ficam protegidos contra escrita durante a etapa. Se precisar fazer isso, PARE e peça aprovação incluindo no
  bloco final: "aprovacao": {"acao": "publicar" | "sobrescrever_cena", "alvo": "...", "motivo": "..."}.
- Se uma ferramenta (Roblox Studio, Blender) estiver indisponível, diga o que não pôde ser feito em "pendencias".
- Nunca exponha credenciais, tokens ou chaves na resposta.
- No Windows, se o comando `python` não existir, use o lançador `py` (ex.: `py -m unittest`)."""


def _block(example: dict) -> str:
    return ("Termine a resposta com um bloco exatamente neste formato (JSON válido):\n```selecktus\n"
            + json.dumps(example, ensure_ascii=False) + "\n```")


def tools_context(limitacoes: list[str], ferramentas: list[str]) -> str:
    parts = []
    if ferramentas:
        parts.append("Ferramentas conectadas relevantes: " + ", ".join(ferramentas) + ".")
    if limitacoes:
        parts.append("Limitações conhecidas agora:\n- " + "\n- ".join(limitacoes))
    return "\n".join(parts)


def plan(pedido, impl, rev, tools_ctx):
    return f"""Você é o PLANEJADOR de uma dupla de agentes coordenada pelo Selecktus.
{AGENT_LABEL[impl]} vai implementar e testar; {AGENT_LABEL[rev]} vai revisar.

Pedido do usuário:
<<<
{pedido}
>>>

Inspecione o projeto em modo somente leitura (não altere nada) e devolva um plano curto (até 7 passos)
com critérios de aceitação verificáveis.
{tools_ctx}

{REGRAS}

Use "subtarefas" apenas quando houver partes independentes em ferramentas diferentes que possam rodar em paralelo
(ex.: modelar um item no Blender enquanto a lógica é preparada no Roblox Studio; a importação depende das duas).
Cada subtarefa: {{"id": "...", "titulo": "...", "ferramenta": "blender" | "roblox" | "arquivos", "depende": ["id"]}}.
Caso contrário deixe "subtarefas": [].

{_block({"plano": ["passo 1", "passo 2"], "criterios": ["critério verificável"], "testes_sugeridos": ["comando ou verificação"], "ferramentas": [], "subtarefas": []})}"""


def implement(pedido, plano_txt, impl_role_note, tools_ctx, subtarefa=None):
    foco = ""
    if subtarefa:
        foco = (f"\nVocê é responsável SOMENTE por esta subtarefa: \"{subtarefa.get('titulo')}\" "
                f"(ferramenta: {subtarefa.get('ferramenta')}). Outra parte pode estar sendo feita em paralelo por outro agente; "
                "não mexa nela.\n")
    return f"""Você é o IMPLEMENTADOR {impl_role_note} coordenado pelo Selecktus.

Pedido original do usuário:
<<<
{pedido}
>>>

Plano aprovado (feito pelo planejador):
{plano_txt}
{foco}
Faça as mudanças necessárias e autorizadas, sem refatorações extras.
{tools_ctx}

{REGRAS}

{_block({"resumo": "o que mudou", "arquivos": ["caminho"], "pendencias": []})}"""


def test(pedido, plano_txt, sugeridos, ferramentas=()):
    jogo = " ou testes de jogo no Roblox Studio (modo Play) quando fizer sentido" if "Roblox Studio" in ferramentas else ""
    return f"""Agora, como TESTADOR, rode as verificações relevantes para o pedido abaixo (testes automatizados, lint, build{jogo}).
Não altere o código nesta etapa.

Pedido: {pedido}
Plano: {plano_txt}
Verificações sugeridas: {", ".join(sugeridos) if sugeridos else "(escolha as relevantes)"}

Registre honestamente o que rodou, o que passou, o que falhou e o que não pôde rodar (com motivo).
{_block({"testes": {"rodou": ["comando"], "passou": ["comando"], "falhou": [], "nao_rodou": [{"item": "...", "motivo": "..."}]}})}"""


def review(pedido, plano_txt, resumo_impl, diff, testes, tools_ctx, rodada):
    diff_txt = diff if diff else "(sem diff do Git: o projeto não é um repositório ou não houve mudança rastreada)"
    extra = "" if rodada == 1 else f"\nEsta é a revisão da correção (rodada {rodada}). Verifique se os problemas anteriores foram resolvidos.\n"
    return f"""Você é o REVISOR coordenado pelo Selecktus. Trabalhe em modo SOMENTE LEITURA: não altere arquivos, cenas,
nem use ferramentas conectadas para editar (Roblox Studio/Blender apenas para inspecionar).{extra}

Pedido original:
<<<
{pedido}
>>>

Plano: {plano_txt}

Resumo da implementação: {resumo_impl}

Testes registrados: {json.dumps(testes, ensure_ascii=False)}

Diff do Git:
```diff
{diff_txt}
```
{tools_ctx}

Aponte só problemas concretos (bug, critério de aceitação não atendido, risco real). Use "mudancas" apenas se houver
pelo menos um problema de gravidade alta ou media.
{_block({"veredito": "aprovado", "problemas": [{"gravidade": "alta|media|baixa", "arquivo": "caminho", "descricao": "...", "sugestao": "..."}]})}"""


def fix(problemas):
    return f"""O revisor apontou estes problemas concretos na sua implementação:
{json.dumps(problemas, ensure_ascii=False, indent=1)}

Corrija apenas esses pontos (CORRIGIR). Depois disso, as verificações afetadas serão rodadas de novo.
{REGRAS}
{_block({"resumo": "o que foi corrigido", "arquivos": ["caminho"], "pendencias": []})}"""


def solo(pedido, tools_ctx):
    return f"""{pedido}

---
(Contexto do Selecktus) {tools_ctx}
{REGRAS}
Se você alterar arquivos, rode as verificações relevantes antes de terminar.
{_block({"resumo": "o que foi feito", "arquivos": [], "testes": {"rodou": [], "passou": [], "falhou": [], "nao_rodou": []}, "pendencias": []})}"""


def handoff(pedido, feito, mudancas, etapa):
    return f"""Você está assumindo uma tarefa que outro agente começou e não pôde terminar (limite de uso ou indisponibilidade).

Pedido original:
<<<
{pedido}
>>>

Etapas já concluídas e seus resultados:
{feito}

Arquivos já alterados no projeto desde o início da tarefa: {", ".join(mudancas) if mudancas else "nenhum"}.
Verifique o estado atual do projeto antes de repetir qualquer coisa. Continue a partir da etapa: {etapa}.
"""


def resume_after_approval(texto):
    return f"""O usuário respondeu no Selecktus: {texto}
Continue a etapa de onde parou, verificando o estado atual do projeto antes de repetir qualquer ação."""

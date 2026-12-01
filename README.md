# Selecktus

Aplicativo desktop local para Windows que coloca **Claude Code** e **OpenAI Codex** no mesmo chat: só um deles ou
os dois trabalhando juntos (um planeja e revisa, o outro implementa e testa). O progresso aparece numa nuvem neural
animada.

## Baixar e instalar (sem código-fonte)

1. Baixe `Selecktus-Setup-<versão>-x64.exe` na página de Releases e execute. Não precisa de administrador: instala em
   `%LOCALAPPDATA%\Programs\Selecktus` e cria atalhos no Menu Iniciar e na Área de Trabalho. Para remover, vá em Configurações > Aplicativos.
   Desde a 0.3.0, o app tem janela própria (Electron, com Chromium embutido) e não depende do Edge nem do WebView2.
   O instalador não é assinado. Se o SmartScreen avisar, clique em "Mais informações" e depois em "Executar assim mesmo".
2. O pacote traz os próprios runtimes (Chromium e Python), então não é preciso instalar nada além dos agentes. Na primeira abertura, o app
   detecta Claude Code e Codex separadamente e mostra como instalar ou fazer login pelo fluxo oficial de cada um.
   Cada pessoa usa as próprias contas.

As instruções curtas de instalação e primeiro uso estão em [packaging/LEIA-ME.txt](packaging/LEIA-ME.txt); o
instalador também copia esse arquivo.

## Rodar a partir do código

Requisitos: Windows 10/11, **Python 3.10+** (testado com 3.14, só biblioteca padrão; não há `pip install`), Microsoft Edge
(já vem no Windows) e os CLIs `claude` e/ou `codex`.

- **Abrir:** dê dois cliques em `Selecktus.cmd` ou rode no PowerShell:

  ```powershell
  & "$env:USERPROFILE\Documents\Selecktus\Selecktus.cmd"
  ```

- **Atalho na Área de Trabalho (opcional):** `powershell -ExecutionPolicy Bypass -File criar-atalho.ps1`
- **Modo de depuração (com console):** `py -m selecktus`; só o servidor: `py -m selecktus --sem-janela`
- **Testes:** `py -m unittest discover -s tests -v`

O app sobe um servidor em `127.0.0.1` (porta aleatória, com token por sessão) e abre uma janela de aplicativo do Edge
com um perfil próprio. Feche a janela para encerrar; uma tarefa em andamento é parada.

Os dados ficam em `%APPDATA%\Selecktus`: `estado.json` (pasta escolhida, modo, histórico, IDs de sessão),
`tarefas\*.json` (progresso de cada tarefa, nó a nó) e `snapshots\` (fotos do projeto usadas para detectar mudanças).
Tudo é redigido antes de ir para o disco ou para a tela, e as credenciais dos CLIs nunca são lidas.

## Login dos agentes

O Selecktus encontra os CLIs no PATH e nos locais padrão do Windows, inclusive o Claude Code embutido no app Claude e o
Codex embutido no app Codex. Na barra do topo há uma pílula por agente; clique para ver **instalação** e
**autenticação** separadamente.

| Agente | Fluxo oficial | Observação |
|---|---|---|
| Claude Code | `claude auth login` (ou `/login` dentro de `claude`) | O login do app Claude Desktop **não** vale para o CLI avulso. |
| Codex | `codex login` | Usa a sessão ChatGPT/API salva em `~/.codex`. |

O botão **Fazer login** abre um terminal com o comando oficial; conclua no navegador e clique em **Verificar de novo**.
Para fixar um executável específico: `SELECKTUS_CLAUDE_CMD` / `SELECKTUS_CODEX_CMD` (lista JSON, ex. `["C:\\...\\claude.exe"]`).

## Como funciona

**Modos:** *Só Claude*, *Só Codex* e *Trabalhar juntos*. No modo juntos o padrão é Claude planejar e revisar e Codex
implementar e testar; **⇄ Inverter** troca os papéis. **Correções** define as rodadas automáticas de correção (padrão 1).

**Nuvem neural:** o painel central mostra uma nuvem de neurônios com névoa azul-escura e violeta. As etapas da tarefa
são os nós clicáveis, e os neurônios de fundo ficam mais discretos. Quando o trabalho ou o contexto passa de uma etapa
para outra, o neurônio de origem acende, uma faísca com rastro percorre o filamento e o destino brilha na chegada; às
vezes o pulso se ramifica pela nuvem. Os pulsos vêm dos eventos reais do orquestrador: por exemplo, quando a Revisão
começa, há pulsos de Testar e também de Implementar e Planejar, que são as fontes de contexto do revisor. A faísca sai
na cor do agente de origem e chega na cor do destino (laranja para Claude, verde-água para Codex). O anel do nó
mostra o estado, com as cores da legenda. Em repouso, a nuvem respira devagar com pulsos discretos. A nuvem se ajusta
ao tamanho do painel e, com "reduzir movimento" ativado no Windows, os pulsos viram realces estáticos.

**Etapas (nós do grafo):** Pedido → Planejar → Implementar → Testar → Revisar → [Corrigir → Testar → Revisar] → Entregar.
Só aparecem os nós relevantes: Corrigir só surge se a revisão apontar problema de gravidade alta ou média, e no modo de
um agente Testar só aparece se houve mudança ou teste. Os estados são *na fila*, *em execução*, *concluído*, *bloqueado*,
*erro* e *pulado*. As conexões animam quando o contexto entra numa etapa (azul) e quando o resultado sai (verde).
Clique num nó para ver o agente, o contexto recebido, a saída, os eventos do processo, os arquivos alterados, os testes
e as pendências.

**Chamadas dos CLIs** (flags conferidas no `--help` do Claude Code 2.1.330 e do codex-cli 0.167):

- `claude -p --output-format stream-json --verbose --permission-mode plan|acceptEdits [--resume ID] [--allowedTools …] [--disallowedTools …] [--mcp-config …]`
- `codex exec --json --skip-git-repo-check -c sandbox_mode="read-only|workspace-write" [-c mcp_servers.X.disabled_tools=[…]] [resume ID] -`

O texto do usuário vai **sempre por stdin**, nunca numa linha de comando de shell; os processos rodam com `cwd` igual à
pasta escolhida. O `codex app-server` foi avaliado como próximo passo para aprovações interativas no Codex. No MVP,
o `exec` atende, com aprovações feitas pelo Selecktus entre execuções.

**Permissões e aprovações** (cartões na conversa):

- **Claude:** permissões negadas no modo `-p` (`permission_denials`) viram um cartão. Ao aprovar, a sessão é retomada
  com `--allowedTools` só para aquele comando.
- **Codex:** se um comando parecer barrado pelo sandbox, o Selecktus pergunta antes de refazer a etapa com acesso total.
- **Publicar o jogo:** `save_place` e `open_cloud_invoke` ficam bloqueados até você aprovar.
- **Arquivos de cena:** `.blend`, `.rbxl` e `.rbxlx` existentes ficam **somente leitura** durante as etapas. O agente
  precisa pedir aprovação para sobrescrever.
- **Revisor e planejador:** rodam somente leitura, inclusive no MCP. Ferramentas de escrita do Roblox Studio e
  `execute_blender_code` ficam bloqueadas nessas etapas.

**Erros tratados separadamente:** limite de uso (salva o progresso e oferece *Retomar depois* ou *Continuar com o outro
agente*), erro de autenticação, CLI ausente, cancelamento (**Parar** encerra a árvore de processos) e falha de execução.

**Parar e retomar:** ao parar, o chat mostra as etapas concluídas e avisa se ficaram alterações no projeto. **Retomar**
continua do último nó salvo. Antes de repetir uma etapa de escrita interrompida, o app compara a pasta com a foto
tirada antes da etapa e pergunta se deve continuar a sessão do agente, refazer do zero ou considerar a etapa concluída.

**Paralelismo:** se o planejador devolver subtarefas independentes em ferramentas diferentes (ex.: modelar no Blender
e preparar a lógica no Studio), elas rodam ao mesmo tempo com agentes diferentes. Há travas por recurso (pasta, cena
do Blender, cena do Roblox), então só um agente escreve em cada um por vez; a importação espera as duas terminarem.

## Abas do painel central

- **Mapa do projeto:** o cérebro 3D fica em destaque. Ele é translúcido, azul com roxo discreto, e tem 650
  neurônios ramificados em três profundidades, com faíscas ciano que acendem o neurônio de destino.
  - **Clicar no cérebro:** a câmera aproxima, a rede decorativa esmaece, a tabela **Projetos** abre e as pastas reais
    viram neurônios ligados às subpastas. A seleção fica sincronizada com a tabela.
  - **Arrastar:** gira o cérebro.
  - **⚡ Modo leve:** reduz o brilho, a névoa, a resolução (0,6×) e os pulsos, sem mudar a rotação, o zoom nem a
    árvore de pastas.
- **Execução:** traz a tarefa atual.
  - Mostra o plano apresentado pela IA (passos e critérios de aceitação), as etapas com o agente responsável, a escrita
    ou somente leitura, o progresso ao vivo, a duração, os testes e o resultado.
  - Aprovações pendentes aparecem no topo, e a aba ganha o sinal ⚠. O botão **Parar** fica sempre visível.
- **Trava de escrita:** a revisão segura a trava de escrita da pasta. Nenhuma correção ou outra escrita começa no
  mesmo projeto antes de a revisão terminar, e o revisor roda em somente leitura.
- **Animação:** pausa quando o mapa está oculto (aba Execução) ou a janela minimizada, e respeita a opção
  "reduzir movimento" do Windows.

### Desempenho medido

Medição feita em janela de 1500×920 com o painel do mapa em 637×705 px, no mesmo PC. Os números saem do modo de
medição (`SELECKTUS_BENCH`).

| Cena | Antes (300 neurônios) | Depois (650 neurônios) | Depois, Modo leve |
|---|---|---|---|
| CPU do app em repouso | 11,5% | 8,5% | 4,8% |
| CPU minimizado | 0% | 0% | 0% |
| Repouso: custo por quadro | 2,22 ms (30 fps) | 2,22 ms (30 fps) | 1,66 ms (22 fps) |
| Giro contínuo | 2,18 ms (30 fps) | 2,22 ms (30 fps) | 1,63 ms (22 fps) |
| Transição de zoom | 2,64 ms (~120 fps) | 2,59 ms (~110 fps) | 1,98 ms (~150 fps) |

Em 3 rodadas seguidas não houve travamentos (intervalos acima de 50 ms).

## Assistente de voz (pt-BR, local)

- **Transcrição local:** usa o Vosk com o modelo `vosk-model-small-pt-0.3`, que vem no instalador. Nenhum áudio sai do
  PC e nenhum áudio bruto é salvo. Não há licença nem serviço pago.
- **Ditado:** o botão 🎤 ou **Ctrl+Alt+V** (atalho global) ouve uma frase e coloca o texto na caixa de mensagem, para
  você corrigir antes de enviar.
- **Palavra "Selecktus"** (opcional, **desligada por padrão**, em "Voz ⚙"): o microfone fica aberto e o reconhecedor
  local procura a palavra. O pedido só é capturado depois de ela ser detectada.
  - Estados: Aguardando "Selecktus", Ouvindo, Processando e Executando.
  - "Desligar microfone" fecha tudo.
- **Ações explícitas** (o texto reconhecido nunca vira comando de terminal):
  - abrir o YouTube;
  - pesquisar no YouTube;
  - abrir um aplicativo autorizado (Calculadora, Bloco de Notas, Paint, Explorador, Blender);
  - clicar num botão de um aplicativo autorizado. A janela controlada aparece na tela, e o clique usa o
    **Windows UI Automation** (Invoke); o clique simulado é só o último recurso.
- **Tarefas de programação:** vão para o Claude Code ou o Codex, no modo e na pasta ativos, com alguns segundos para
  corrigir ou cancelar.
- **Confirmação explícita** (mostra a ação e o alvo exatos) antes de enviar mensagens, publicar, instalar, apagar ou
  sobrescrever, comprar ou alterar configurações do sistema. Pedidos ambíguos pedem esclarecimento.
- **Ctrl+Alt+End** (global) interrompe o assistente: fecha o microfone, cancela as ações e as contagens.
- **Resposta falada** (opcional): usa as vozes pt-BR locais do Windows (Maria e Daniel).
- **Limitações do modelo pequeno:** "Selecktus" não está no vocabulário, então a ativação compara pela pronúncia.
  Alguns termos técnicos são corrigidos por um glossário (ex.: "vender" → "Blender" no fim da frase). Por isso a
  transcrição sempre aparece antes de qualquer ação sensível.

## Roblox Studio e Blender (MCP)

A gaveta de status mostra, para cada ferramenta, se o aplicativo está disponível e quais servidores MCP cada CLI enxerga
(`claude mcp list` e `codex mcp list --json`).

- **Roblox Studio:** os dois CLIs já têm o servidor `Roblox_Studio`. Abra o place no Studio e ative o MCP do Studio.
- **Blender:** o Codex já tem o servidor `blender` (`uvx mcp-for-blender`, `localhost:9876`). O Claude não tem; o
  Selecktus injeta o mesmo servidor via `--mcp-config` em cada execução, sem mexer nas configurações do usuário. Abra o
  Blender 5.3 e conecte o add-on MCP na porta 9876.

Quando uma ferramenta está indisponível, a limitação é registrada na etapa e aparece nas pendências da entrega. O grafo
mostra um selo **Studio**/**Blender** no nó enquanto o agente usa a ferramenta.

## Arquitetura desktop

`desktop/` contém o app Electron:
- `main.js` abre a janela (com `contextIsolation` e `sandbox`), inicia o serviço local
  `resources/servidor/selecktus-servidor.exe --sem-janela --pai <pid>`, lê a URL com token pelo stdout e o encerra
  (`taskkill /T`) ao fechar.
- O serviço também se encerra sozinho se o processo do app morrer (`--pai`).
- `preload.js` expõe só o seletor de pasta nativo.
- Links externos abrem no navegador padrão.

Para desenvolver: `cd desktop; npm install; npm start` (usa `py -m selecktus`). O modo antigo,
`py -m selecktus` com janela do Edge, continua disponível para depuração.

## Gerar o instalador

```powershell
py -m pip install --user pyinstaller
winget install OpenJS.NodeJS.LTS
powershell -ExecutionPolicy Bypass -File packaginguild.ps1
```

O script roda os testes e confere se a versão é a mesma em `selecktus/__init__.py` e em `desktop/package.json`. Em
seguida, empacota o serviço com o Python embutido (PyInstaller, `build/dist/selecktus-servidor`) e gera o app Electron
e o instalador NSIS (electron-builder) em `release/Selecktus-Setup-<versão>-x64.exe`, junto com o `SHA256SUMS.txt`.
`packaging/instalador.nsh` remove a instalação 0.2.x, feita com Inno Setup, antes de instalar. O pacote leva só `selecktus/` e `web/`:
nenhum dado do usuário, sessão, credencial ou configuração de MCP. Os dados de cada pessoa ficam no `%APPDATA%\Selecktus`
dela. A versão fica em `selecktus/__init__.py`.

## Página de download (docs/)

A página (`docs/index.html`, publicada no GitHub Pages) é gerada a partir de `packaging/pagina/modelo.html`.

```powershell
py packaging\gerar_pagina.py --estavel 0.3.1 --beta 0.4.0-beta.2 --tarefa <tarefa.json> --clis "Claude Code 2.1.330 e codex-cli 0.167.0-alpha.3.2"
```

- **Links estáticos:** os links de download, das notas e do SHA-256 são gravados direto no HTML. Assim funcionam sem
  JavaScript e sem a API do GitHub. O JavaScript só atualiza os links se a API indicar uma release estável mais nova.
- **Beta publicada:** use `--beta-publicada` quando a beta virar uma pre-release pública. Sem a opção, a página avisa
  que a beta é só um build local.
- **Tarefa real:** `--tarefa` é o JSON salvo pelo Selecktus de uma execução real. A página copia dele o pedido, os
  agentes, o diff, os testes e o parecer, sem editar. A demonstração usa o projeto `exemplos/calculadora`.
- **Capturas:** as capturas em `docs/media` vêm do próprio app, pelo modo de capturas do Electron
  (`SELECKTUS_CAPTURAS=<roteiro.json>`).

## Estrutura

```
selecktus/  voz.py (microfone + Vosk) · assistente.py (ações, UI Automation) · clis.py (detecção, login, MCP) · agents.py (processos e parsers) · orchestrator.py (fluxo, grafo,
            aprovações, retomada) · prompts.py · projectstate.py (fotos/diff) · store.py · server.py · __main__.py
web/        index.html · app.css · app.js (chat, abas, Execução, voz) · cerebro.js (cérebro 3D e mapa do projeto)
desktop/    main.js · preload.js · carregando.html · package.json (Electron + electron-builder)
packaging/  build.ps1 · instalador.nsh · launcher.py · gerar_icone.py · selecktus.ico · LEIA-ME.txt
docs/       página de download (GitHub Pages)
tests/      test_fluxos.py (fluxos com CLIs simulados) · test_agentes.py (parsers com saídas reais) · fakes/fake_agent.py
```

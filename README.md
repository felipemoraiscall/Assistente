# Claudinho — fale com o Claude Code por voz

Fica na bandeja do Windows ouvindo. Só age quando você diz **"Claudinho"**. Tudo de voz roda local (não gasta tokens).

```
"Claudinho, roda os testes"  →  digita "roda os testes" no Claude Code desktop e aperta Enter
Claude termina               →  hook avisa o Claudinho  →  ele lê a resposta em voz alta
```

## Como ele decide
| Você fala | O que acontece |
|---|---|
| "Claudinho, abre o projeto X" / "Ô Claudinho, …" / "…, Claudinho." | Envia direto |
| "Claudinho" (só o nome) | Bipe e espera o pedido |
| Conversa sem "Claudinho" | Nada |
| "Ontem o Claudinho arrumou…" / "Cláudio, …" (dúvida) | Pergunta ao modelo local (Ollama). Se ainda houver dúvida, pergunta em voz alta: *"É comigo? Quer que eu envie: …?"* e só envia com "sim" |

## Baixar
- Placa NVIDIA (recomendado): https://github.com/felipemoraiscall/Assistente/releases/download/instalador/Claudinho-Setup-gpu.exe
- Sem placa NVIDIA: https://github.com/felipemoraiscall/Assistente/releases/download/instalador/Claudinho-Setup-cpu.exe

Depois de instalado, ele **se atualiza sozinho** (só o código, ~100 KB). Instalador novo só quando mudar alguma dependência; ele avisa.

## Instalar
1. **Ollama** (opcional, usado nas dúvidas e para resumir respostas longas): instale em ollama.com e rode `ollama pull qwen2.5:3b`. Sem ele, toda dúvida vira pergunta em voz alta.
2. Rode o **Claudinho-Setup.exe** (não precisa de admin). Marque "Iniciar com o Windows".
3. Na 1ª execução ele baixa os modelos de transcrição (~600 MB; a porcentagem aparece ao passar o mouse no ícone) e instala os hooks em `%USERPROFILE%\.claude\settings.json` (faz backup antes).
4. Deixe o Claude Code desktop aberto na conversa onde quer trabalhar.

## Painel
Clique no ícone da bandeja (ou "Abrir painel") e ele abre no navegador: status, digitar um comando em vez de falar, histórico do que ele ouviu/respondeu/enviou, voz e todos os ajustes. Dá para salvar nos favoritos.

## Bandeja (clique direito no ícone)
Cores: verde ouvindo · amarelo pensando · azul falando · cinza mic desligado · roxo carregando.
- **Abrir painel** (clique esquerdo no ícone) · **Microfone ligado**
- **Voz**: vozes Piper pt-BR (Faber, Cadu, Jeff, Edresson, Tugão) + vozes instaladas no Windows (Maria, Daniel…). Ao escolher, ele fala uma amostra. Tem "Ouvir todas as vozes" e velocidade.
- **Sensibilidade**: baixa = menos falsos alarmes; alta = entende melhor com ruído.
- **Pausa que encerra a frase**: curta / normal / longa.
- **Respondo rápido antes de mandar pro Claude**: "Beleza, mandei pro Claude mudar o botão."
- **Respondo perguntas simples sozinho**: papo e perguntas gerais o modelo local responde na hora; tarefas vão para o Claude.
- **Ler respostas**: só de comandos por voz (padrão) · sempre · nunca.
- **Enviar para**: Claude Code desktop (padrão, você vê tudo no app) ou CLI em segundo plano (`claude -p --continue`, útil se a janela der problema).
- Iniciar com o Windows · Reinstalar hooks · Procurar atualização · Abrir configurações · Abrir log.

Ajustes finos em `%APPDATA%\Claudinho\config.json` (ex.: `whisper_model`, `ollama_model`, `silence_ms`, `max_speech_chars`).

## Gerar o .exe
**Opção A — GitHub:** cada push no `main` publica a atualização leve (release `code-latest`). Se mudar dependências (`requirements*.txt`, `launcher.py`, `build.ps1`), a Action também gera os instaladores na release `instalador`. Ao mudar dependências, suba `BASE_VERSION` em `launcher.py`.

**Opção B — no seu PC:** instale Python 3.11 e Inno Setup 6, depois:
```powershell
powershell -ExecutionPolicy Bypass -File build.ps1        # CPU
powershell -ExecutionPolicy Bypass -File build.ps1 -Gpu   # usa a GTX 1050 (instalador ~1 GB maior)
```
Sai em `Output\Claudinho-Setup.exe`.

Rodar sem compilar: `pip install -r requirements.txt` e `pythonw launcher.py`.

## Limitações
- O modo desktop cola o texto na janela do Claude e aperta Enter: o campo de mensagem precisa estar na conversa certa.
- Os hooks valem para o Claude Code (desktop e terminal) que lê `~/.claude/settings.json`.
- Enquanto ele fala, o microfone fica pausado (use "Parar de falar" na bandeja).
- Na CPU, cada frase leva ~1–2 s para ser entendida; com `-Gpu`, bem menos.

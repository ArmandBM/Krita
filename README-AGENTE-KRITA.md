# Agente de débitos técnicos para Krita — release (C++17 / Qt5)

Pacote adaptado para ArmandBM/Krita a partir do agente atualmente publicado em ArmandBM/CondoManagerSite, preservando o schema, as funções de remediação inspiradas em SQALE e os seis modelos NanoGPT. Os coeficientes SQALE são parâmetros experimentais, não valores oficiais.

## Base desta edição

Repositório recriado: https://github.com/ArmandBM/Krita
Commit inspecionado: `e3245da05c43ce07a8ba13e44ef984d092e43c16`.
O CMakeLists.txt declara 5.3.6-prealpha (Qt5) e 6.0.6-prealpha (Qt6); não é possível afirmar que o checkout corresponde a uma tag final de release. A configuração do agente permanece Linux/Qt5.

Este ZIP consolida o agente original e as correções das três execuções anteriores:
- Dependências Qt Quick Controls 2 (desenvolvimento e runtime QML).
- Testes HDR: detecção da extensão específica por compilação CMake; apenas a conversão HDR nativa fica QSKIP quando a extensão do Qt5 não está disponível. SDR e operações internas continuam sendo testadas. A lista de testes do novo checkout foi preservada.
- Cinco arquivos .directory restaurados nas categorias de templates (animation, comics, design, dslr, texture), provenientes do repositório oficial KDE/krita (master), conforme o pacote anterior. O .gitignore contém uma exceção restrita a esses recursos.
- A etapa de build checa todos os cinco metadados antes de configurar/compilar, para detectar rapidamente o problema de instalação já conhecido.
- Logs simultâneos no GitHub Actions e no artefato; timeout e falhas seguem bloqueando publicação.
- Cache de compilação ccache de 2 GB, restaurado por execução, salvo somente em baseline_only não cancelada, inclusive se a baseline falhar. Nenhum cache de patches feitos pela IA é publicado. O repositório recriado inicia com cache potencialmente frio.

## Instalação

1. Extraia o ZIP na raiz de uma cópia de ArmandBM/Krita. **Não substitua o README original do Krita.** O ZIP inclui uma versão da .gitignore derivada do novo checkout e três arquivos de testes adaptados; confira o diff antes de integrar. Inclua arquivos ocultos.
2. Em uma branch de instalação, adicione os arquivos do pacote ao Git. Confirme especialmente os cinco .directory e o workflow em .github. Exemplo (Git Bash, PowerShell ou terminal):
   ```bash
   git add -- .gitignore .github/workflows/technical-debt-agent.yml technical-debt-agent README-AGENTE-KRITA.md libs/ui/tests/CMakeLists.txt libs/ui/tests/KisSurfaceColorSpaceWrapperTest.cpp libs/ui/tests/KisSurfaceColorSpaceWrapperTest.h krita/data/templates/animation/.directory krita/data/templates/comics/.directory krita/data/templates/design/.directory krita/data/templates/dslr/.directory krita/data/templates/texture/.directory
   git diff --cached --stat
   ```
   Abra um PR e revise antes de integrar à branch principal.
3. Em Settings → Secrets and variables → Actions, crie o secret de repositório `NANOGPT_API_KEY`.
4. Para a publicação automática de PRs draft, verifique Settings → Actions → General: a política do repositório/organização deve permitir ao GitHub Actions criar pull requests. Mantenha a proteção da branch principal e revisão humana; este pacote não modifica as configurações do GitHub.
5. Não use runners persistentes com credenciais pessoais para executar código proposto por IA. O workflow usa runners GitHub-hosted separados.

## Primeira execução (essencial)

Em Actions → **Krita Technical Debt Agent** → Run workflow, selecione a branch principal:

- `baseline_only=true`: instala dependências, configura CMake, compila, instala e executa CTest sem chamar NanoGPT nem publicar PRs.
- O runner é Ubuntu 24.04 com Qt5. A lista de dependências em `install-deps-ubuntu.sh` inclui a correção que permitiu a compilação completa no checkout anterior, mas a compatibilidade desta revisão precisa ser confirmada em uma execução real.
- Se o job falhar, consulte os logs de instalação e os artefatos `validated-proposals` (baseline.log, baseline-cmake.yaml, baseline-ctest.xml quando disponíveis). Não desative testes para contornar falhas. Ajuste o ambiente de build primeiro.
- O CI original usa infraestrutura KDE/GitLab e dependências próprias. Caso as bibliotecas de Ubuntu sejam insuficientes, será necessário ajustar as versões ou preparar imagem/ambiente de build compatível; não há fallback para publicar sem testes.

### Execução de análise e publicação

| Input | Padrão | Significado |
|---|---|---|
| module | libs/image | Escopo para descoberta e remediação |
| model | openai/gpt-6.1-sol | Identificador enviado ao NanoGPT |
| max_findings | 2 | Meta máxima de patches (1–10); não garantia de PRs |
| publish | true | false = diagnóstico sem remediação ou build |
| baseline_only | false | true = compilar/testar apenas a baseline, sem IA |

Sugestão de piloto: baseline_only=true; depois baseline_only=false, module=libs/image, max_findings=1, publish=true. Gradualmente aumente max_findings se o runner comportar o tempo/disco. Limite de validação: 360 minutos no job, 150 minutos por build/teste (baseline e patches). Com vários patches, o limite geral pode impedir a conclusão da execução. Use jobs de compilação prudentes (padrão 2) e monitore uso de disco.
 
## Fluxo

- Analyze: coleta issues e PRs, mantém somente propostas do modelo atual e PRs convencionais, filtra duplicidades com PRs abertos; fechados/integrados permanecem histórico. A descoberta usa até 3 rodadas de reposição, mantendo a confiança alta e o limite de patches. A comparação semântica depende do prompt; não é uma garantia matemática. O checkout de análise é raso e apenas do commit solicitado; não expõe deliberadamente refs de outras propostas.
- Validate: mesmo commit da execução; compila e testa primeiro a baseline. Cada patch aprovado no filtro é aplicado individualmente a uma worktree limpa do mesmo commit, com CMake/Ninja, instalação temporária e CTest sobre testes habilitados. Usa display virtual Xvfb/DBus. A validação não aceita zero testes executados nem falhas. Testes marcados quebrados no upstream não são habilitados adicionalmente; suites longas usam o modo rápido previsto pelo Krita. Os logs são transmitidos em tempo real e preservados no artefato; o cache acelera recompilações quando há hits. CMake, testes e ambiente de build não têm acesso ao secret NanoGPT nem credenciais de escrita do GitHub configuradas pelo workflow.
- Publish: novo job, não executa a aplicação modificada, comprova commit/modelo/escopo e hashes dos arquivos registrados como aprovados, verifica novamente PRs abertos, publica uma branch distinta por execução/tentativa e um PR draft por débito. Se a branch principal avançou, exige nova execução. Não faz merge.

## Limites de escopo e qualidade

- Arquivos de código C/C++ e UI nas árvores libs/, plugins/ e krita/; o módulo selecionado restringe os caminhos editáveis. Não altera CMakeLists.txt, scripts, pipelines, credenciais, arquivos vendorizados identificáveis pelo caminho, links simbólicos nem modos executáveis.
- Novos casos de testes devem entrar em suites já registradas. Débitos que exijam alterar a configuração de build ou outras áreas podem ser registrados em modo diagnóstico.
- A validação cobre configuração Linux/Qt5 e dependências efetivamente disponíveis; não certifica Qt6, Windows, macOS, todos os plugins opcionais, nem todos os cenários gráficos.
- A meta de patches é anterior à validação: rejeitados por CMake/CTest ou publicação não provocam novas chamadas de descoberta.
- Não constitui sandbox absoluto contra código malicioso, nem garantia de segurança ou correção semântica. Não inclua dados de produção nos runners e revise os PRs.
- Limites de contexto e coleta de PRs: últimas 100 propostas históricas, até 1000 PRs abertos (falha se alcançar o limite), 50 issues. O modelo não deve investigar propostas de outros modelos; conteúdo do código e histórico integrado permanece disponível.
- A versão do Codex CLI e a disponibilidade dos modelos do NanoGPT são as da execução; o workflow mantém o identificador GLM 5.3 fornecido pelo usuário. Os custos das chamadas de IA são separados dos builds.

## Relatórios

- debt-proposals: findings.json, discovery-report.json, patches e metadados.
- validated-proposals: validation-report.json, logs, XML do CTest, logs de configuração quando disponíveis, patches e metadados aprovados.
- Os testes do orquestrador podem ser executados localmente com `python technical-debt-agent/tests/test_agent.py`; usam um repositório temporário real, mas simulam IA e compilação.

## Verificação do pacote

Testes locais do orquestrador executados com Git real e IA/build simulados. Sintaxe dos scripts Python/Bash e estrutura YAML/TOML/JSON verificada. A compilação e os testes reais do novo checkout ainda não foram executados. Podem existir outras dependências ou recursos ausentes; o agente permanece fail-closed e não publica PRs caso a baseline falhe.

## Fontes usadas para a adaptação

- https://github.com/ArmandBM/Krita/blob/main/CMakeLists.txt
- https://github.com/KDE/krita/tree/master/krita/data/templates
- https://github.com/ArmandBM/Krita/blob/main/.kde-ci.yml
- https://github.com/ArmandBM/Krita/blob/main/build-tools/ci-scripts/linux.yml
- https://github.com/ArmandBM/Krita/blob/main/libs/image/tests/CMakeLists.txt
- https://packages.ubuntu.com/source/noble/krita
- https://docs.krita.org/en/untranslatable_pages/building_krita.html

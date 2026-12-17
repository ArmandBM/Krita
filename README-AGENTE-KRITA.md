# Agente de débitos técnicos — Krita / descoberta auditada e validação direcionada

Atualização incremental para ArmandBM/Krita, commit a3a6e5e401bf0152e1b4f9650e82106098df00d6.
Este ZIP contém apenas os arquivos alterados e o novo script de preparação.
Requer a versão anterior com validação direcionada já instalada.
Mantém as correções de Qt Quick Controls 2, HDR, .directory e .gitignore,
os seis modelos NanoGPT, a avaliação SQALE (coeficientes experimentais),
isolamento de modelos, deduplicação, tratamento de PRs fechados e reposição
na descoberta, com até 10 propostas. Não faz merge automaticamente.

## Instalação
Extraia na raiz do checkout, incluindo arquivos ocultos. Revise o diff,
crie uma branch e faça commit/PR. Não sobrescreva alterações posteriores
sem revisar os arquivos. Configure NANOGPT_API_KEY como secret do repositório.
Permita ao GitHub Actions criar Pull Requests draft e mantenha a revisão humana.
O README original do Krita não é substituído.

## Execução
Actions → Krita Technical Debt Agent → Run workflow, branch principal.
Piloto recomendado: baseline_only=false, publish=false, module=libs/image,
max_findings=2. Após confirmar a leitura e os achados, use publish=true. Model: selecione o modelo desejado.
Em modo publish=false apenas a análise de IA é feita (sem build/PR).
baseline_only=true é opcional e requer uma biblioteca específica (ex.: libs/image,
libs/brush). Nesse modo, não há patch; executa os testes registrados da biblioteca
selecionada, sem gastar créditos NanoGPT. Não use module=all, libs, plugins ou
krita em baseline_only: o agente recusa esses escopos amplos.

## Descoberta auditada
- O job analyze instala o Bubblewrap do sistema e testa isolamento de usuário e
  rede antes de chamar NanoGPT. Caso a sonda falhe, procura o perfil AppArmor
  específico do Bubblewrap distribuído pelo Ubuntu; nunca desabilita a
  proteção global ou o sandbox. Se a sonda continuar falhando, o job falha.
- O Codex utiliza aprovação nunca (sem solicitação interativa) e conserva
  read-only para descoberta e workspace-write para remediação.
- A instrumentação JSONL exige que o turno termine e que exista pelo menos
  um comando bem-sucedido com indício de leitura de fonte no escopo.
  Listagens de arquivos não contam. O prompt solicita pelo menos cinco arquivos
  diferentes por rodada quando possível; não é uma prova de cobertura.
- Se houver erro de sandbox, turno incompleto ou falta de evidência mínima,
  o job falha e não segue para validação/publicação. Se não houver achados
  com evidências de leitura, continua até três rodadas inclusive no diagnóstico.
  O modelo recebe as áreas exploradas anteriormente. Não força achados.
- Consulte debt-proposals/discovery-report.json: analysis_status, discovery_rounds,
  source_read_commands e source_paths. Os caminhos são identificados por heurística
  nos comandos/saídas, e não constituem uma contagem exata de arquivos lidos.
  completed_no_findings_in_sample significa zero candidatos na amostra, não
  ausência de débitos no projeto inteiro. Logs brutos da IA não são anexados.
- Se o preflight falhar, consulte Prepare and verify Codex sandbox nos logs.
  A sonda é necessária, mas não garante que o Codex funcione no runner real.

## Nova validação
1. Aplica o patch em worktree isolada somente para identificar o diff.
2. Configura CMake/Ninja com Qt5 e consulta CMake File API codemodel-v2 e
   CTest --show-only=json-v1. Não inicia uma compilação global.
3. Mapeia fontes aos alvos que as contêm; cabeçalhos também podem ser associados
   ao arquivo de implementação com mesmo nome e diretório. Testes modificados
   diretamente são associados aos próprios executáveis CTest.
4. Para produção, seleciona testes registrados que dependem dos alvos afetados
   e têm correspondência por nome do arquivo ou include correspondente.
   Trata-se de uma heurística conservadora de associação, não prova de cobertura.
5. Compila somente os alvos afetados e executáveis selecionados (e dependências
   transitivas obrigatórias). Executa CTest com regex exata de nomes selecionados.
6. Valida primeiro a baseline limpa e depois o patch, com os mesmos alvos/testes.
   A seleção do patch deve ser igual à da baseline antes do build do patch.
7. Exige relatório JUnit com exatamente os testes selecionados e todos aprovados.
   Se o mapeamento não for confiável, houver dependências especiais de testes,
   um teste não estiver registrado ou houver falha, rejeita somente aquela
   proposta; as outras continuam. Não há fallback para suíte completa nem
   publicação sem teste.

Não executa cmake --install, nem compila a aplicação inteira deliberadamente.
CMake ainda configura a árvore completa e Ninja pode precisar compilar muitas
bibliotecas transitivas. Alguns testes exigem recursos/plugins instalados;
nesses casos podem falhar e são rejeitados, não ignorados. Não testa todas as
regressões possíveis; os PRs são draft e precisam de revisão humana.
Em particular, a associação por nome/include não garante que todas as
dependências indiretas ou todos os caminhos de execução foram exercitados.

## Artefatos e limites
- validated-proposals: validation-report.json, <id>-baseline-plan.json,
  <id>-plan.json, logs, XML CTest e patches aprovados; o PR registra alvos/testes.
- Cache ccache (2 GB), compartilhado na execução; persistente salvo apenas
  em baseline_only não cancelada. O novo build-and-test.sh muda a chave anterior.
- Tempo máximo 150 min por baseline ou patch; 360 min no job inteiro.
- As propostas ainda são limitadas a arquivos C/C++/UI de libs, plugins, krita;
  arquivos de build, workflows e scripts não entram na remediação automática.
- A reposição ocorre durante a descoberta, não após rejeição pela validação.
- Sem credenciais de escrita ou secret NanoGPT no ambiente de build. Não é
  sandbox absoluto; mantenha revisão de segurança de código proposto por IA.

## Verificação
Testes locais do agente: python technical-debt-agent/tests/test_agent.py.
Os testes simulam IA, build e o codemodel. Validam seleção de testes, bloqueio
de arquivos sem mapeamento, filtro de testes não relacionados, logs, timeout,
baseline e patch. A compilação e o CTest reais do Krita não foram exercitados
neste ambiente; a primeira execução no GitHub Actions ainda é necessária.

A atualização de descoberta também foi testada localmente por eventos JSONL simulados, incluindo ausência de leitura e rodadas vazias; não houve chamada NanoGPT nem teste em runner hospedado.

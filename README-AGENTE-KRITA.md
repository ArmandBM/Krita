# Agente de débitos técnicos — Krita / validação direcionada

Adaptado ao repositório ArmandBM/Krita, commit 619988350a9cb0a1c8511df998b82035bf53a120.
Este é o pacote consolidado anterior com a nova estratégia de validação.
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
Piloto recomendado: baseline_only=false, publish=true, module=libs/image,
max_findings=1. Model: selecione o modelo desejado.
Em modo publish=false apenas a análise de IA é feita (sem build/PR).
baseline_only=true é opcional e requer uma biblioteca específica (ex.: libs/image,
libs/brush). Nesse modo, não há patch; executa os testes registrados da biblioteca
selecionada, sem gastar créditos NanoGPT. Não use module=all, libs, plugins ou
krita em baseline_only: o agente recusa esses escopos amplos.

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

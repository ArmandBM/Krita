import json
import os
import pathlib
import re
import sys

issues_path = pathlib.Path(sys.argv[1])
prs_path = pathlib.Path(sys.argv[2])
output_path = pathlib.Path(sys.argv[3])

model = os.environ['AI_MODEL']

issues = json.loads(issues_path.read_text(encoding='utf-8'))
pull_requests = json.loads(prs_path.read_text(encoding='utf-8'))
# Prioriza a listagem dedicada dos PRs abertos e elimina registros repetidos.
if len(sys.argv) > 4:
    open_prs = json.loads(pathlib.Path(sys.argv[4]).read_text(encoding='utf-8'))
    if len(open_prs) >= 1000:
        raise SystemExit('Limite de PRs abertos atingido; verifique a paginação')
    by_number = {pr['number']: pr for pr in pull_requests}
    by_number.update({pr['number']: pr for pr in open_prs})
    pull_requests = list(by_number.values())
filtered_prs = []

for pr in pull_requests:
    title = pr.get('title') or ''
    branch = pr.get('headRefName') or ''

    is_agent_pr = (
        title.startswith('[TD-')
        or branch.startswith('technical-debt/')
    )

    # Preservar PRs convencionais dos desenvolvedores.
    if not is_agent_pr:
        filtered_prs.append(pr)
        continue

    # Identificar o modelo no título do PR.
    match = re.match(r'^\[TD-[0-9a-f]{12}\]\s+\[([^\]]+)\]', title)
    pr_model = match.group(1) if match else None

    # Preservar somente PRs do modelo atual.
    if pr_model == model:
        filtered_prs.append(pr)
        continue

    print(
        f"[CONTEXT] PR #{pr['number']} ignorado. "
        f"Modelo: {pr_model or 'desconhecido'}",
        flush=True
    )

context = {'issues': issues, 'pull_requests': filtered_prs}
output_path.write_text(
    json.dumps(context, ensure_ascii=False, indent=2),
    encoding='utf-8'
)

print(f"[CONTEXT] Modelo atual: {model}")
print(f"[CONTEXT] PRs coletados: {len(pull_requests)}")
print(f"[CONTEXT] PRs mantidos: {len(filtered_prs)}")
print(f"[CONTEXT] PRs ignorados: {len(pull_requests) - len(filtered_prs)}")

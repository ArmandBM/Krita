import pathlib, subprocess, sys, os, json, re, tempfile
from agent import normalized_title, open_model_prs, debt_key
from scope import staged_paths, SCOPES
from validate import digest, publication_entries, validation_description
folder=pathlib.Path(sys.argv[1]); base=os.environ['BASE']; original=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()

model = os.environ['AI_MODEL']
scope = os.environ['DEBT_SCOPE']
if scope not in SCOPES:
    raise SystemExit('Escopo inválido')
report = json.loads((folder/'validation-report.json').read_text())
policy = os.environ.get('VALIDATION_POLICY', 'strict')
if report.get('validation_mode') != 'targeted-flex-v1' or report.get('baseline') != 'per_patch' or report.get('policy') != policy or (report['base_commit'], report['model'], report['scope']) != (original, model, scope):
    raise SystemExit('Relatório de validação incompatível')
approved = publication_entries(report, policy)
remote = subprocess.check_output(['git','ls-remote','--heads','origin',f'refs/heads/{base}'],text=True).split()
if not remote or remote[0] != original:
    raise SystemExit('Branch base avançou: execute novamente contra o novo commit')
run_id = os.environ['GITHUB_RUN_ID']
run_attempt = os.environ['GITHUB_RUN_ATTEMPT']
model_slug = re.sub(r'[^a-z0-9-]+', '-', model.lower()).strip('-')


def run(*a): subprocess.run(a,check=True)

run('git','config','user.name','technical-debt-agent[bot]'); run('git','config','user.email','technical-debt-agent[bot]@users.noreply.github.com')


for patch in sorted(folder.glob('*.patch')):
    key=patch.stem
    if not re.fullmatch('[0-9a-f]{12}',key): continue
    branch=f'technical-debt/{model_slug}/{key}-{run_id}-{run_attempt}'
    if key not in approved:
        continue
    meta = patch.with_suffix('.json')
    if digest(patch) != approved[key]['patch_sha256'] or digest(meta) != approved[key]['metadata_sha256']:
        raise SystemExit('Artefato diferente do validado')
    d=json.loads(meta.read_text())
    if debt_key(d) != key:
        raise SystemExit('ID do débito não corresponde aos metadados')
    # Reconfere apenas PRs abertos do mesmo modelo antes de publicar.
    open_prs = json.loads(subprocess.check_output(
        ['gh', 'pr', 'list', '--state', 'open', '--limit', '1000', '--json', 'title,state'], text=True))
    if len(open_prs) >= 1000:
        raise SystemExit('Limite de PRs abertos atingido; verifique a paginação')
    if any(pr['key'] == key or normalized_title(pr['title']) == normalized_title(d['title'])
           for pr in open_model_prs(open_prs, model)):
        print(f'[SKIP] PR aberto do mesmo modelo: {key}', flush=True)
        continue
    if subprocess.check_output(['git','ls-remote','--heads','origin',branch],text=True).strip():
        print(f'[SKIP] Branch desta tentativa já existe: {branch}', flush=True)
        continue
    body='\n\n'.join(f'**{label}**\n{d[field]}' for label,field in [('Categoria','category'),('Evidências','evidence'),('Contexto','context'),('Impacto e necessidade','impact'),('Solução proposta','solution'),('Riscos','risk'),('Confiança','confidence'),('Função SQALE','formula'),('Teste sugerido','test')])
    body = validation_description(approved[key]) + "\n\n" + body
    body += f'\n\nEsforço estimado: {d["minutes"]} minutos.\n\nID: {key}'
    body += "\n\nAlvos compilados: " + (", ".join(approved[key]["targets"]) or "nenhum confirmado")
    body += "\n\nTestes CTest aprovados: " + (", ".join(approved[key]["tests"]) or "nenhum")
    body += "\n\nArquivos sem teste associado ou confirmado: " + (", ".join(approved[key]["untested_paths"]) or "nenhum identificado")
    body += f"\n\n[Logs e relatório da execução](https://github.com/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{run_id})"
    run('git','switch','--detach',original); run('git','switch','-c',branch)
    run('git','apply','--index',str(patch))
    if sorted(staged_paths(pathlib.Path.cwd(), scope)) != sorted(approved[key]['paths']):
        raise SystemExit('Arquivos do patch não correspondem ao relatório')
    
    run('git','-c','core.hooksPath=/dev/null','commit','-m',f'Technical debt {key}')
    run('git','push','origin',f'HEAD:refs/heads/{branch}')

    run(
        'gh', 'pr', 'create',
        '--draft',
        '--base', base,
        '--head', branch,
        '--title', f'[TD-{key}] [{model}] ' + d['title'][:150],
        '--body', body
    )

print(f'[PUBLISH] Propostas elegíveis no relatório: {len(approved)}', flush=True)

import pathlib, subprocess, sys, os, json, re, tempfile
from agent import normalized_title, open_model_prs
from scope import staged_paths, SCOPES
from validate import digest
folder=pathlib.Path(sys.argv[1]); base=os.environ['BASE']; original=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()

model = os.environ['AI_MODEL']
scope = os.environ['DEBT_SCOPE']
if scope not in SCOPES:
    raise SystemExit('Escopo inválido')
report = json.loads((folder/'validation-report.json').read_text())
if report.get('baseline') != 'passed' or (report['base_commit'], report['model'], report['scope']) != (original, model, scope):
    raise SystemExit('Relatório de validação incompatível')
approved = {item['key']: item for item in report['validated']}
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
    run('git','switch','--detach',original); run('git','switch','-c',branch)
    run('git','apply','--index',str(patch))
    if not staged_paths(pathlib.Path.cwd(), scope):
        raise SystemExit('Patch vazio')
    
    run('git','-c','core.hooksPath=/dev/null','commit','-m',f'Technical debt {key}')
    run('git','push','origin',f'HEAD:refs/heads/{branch}')

    body='\n\n'.join(f'**{label}**\n{d[field]}' for label,field in [('Categoria','category'),('Evidências','evidence'),('Contexto','context'),('Impacto e necessidade','impact'),('Solução proposta','solution'),('Riscos','risk'),('Confiança','confidence'),('Função SQALE','formula'),('Teste sugerido','test')])
    body+=f'\n\nEsforço estimado: {d["minutes"]} minutos.\n\nValidação: baseline e patch aprovados em Linux/Qt5, configuração CMake, build, instalação e CTest (testes registrados e habilitados). Não valida outras plataformas. Revisão humana obrigatória.\n\nID: {key}'

    run(
        'gh', 'pr', 'create',
        '--draft',
        '--base', base,
        '--head', branch,
        '--title', f'[TD-{key}] [{model}] ' + d['title'][:150],
        '--body', body
    )

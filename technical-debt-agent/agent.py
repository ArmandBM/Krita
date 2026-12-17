import hashlib, json, os, pathlib, re, subprocess, tempfile, unicodedata
from scope import SCOPES, staged_paths, allowed_path
ROOT=pathlib.Path.cwd()
AGENT=ROOT/'technical-debt-agent'

def run(*args, cwd=ROOT, env=None, capture=False):
    return subprocess.run(args,cwd=cwd,env=env,check=True,text=True,stdout=subprocess.PIPE if capture else None).stdout

# A saída JSONL é emitida pelo CLI, não pelo texto livre do modelo.
SOURCE_PATH = re.compile(r'(?<![\w.-])(?:libs|plugins|krita)/[\w./+@-]+\.(?:cpp|cxx|cc|c|hpp|hxx|hh|h|inl|ipp|ui)\b')
READ_COMMAND = re.compile(r'\b(?:cat|sed|head|tail|rg|grep|nl|awk|git\s+show)\b')
LIST_ONLY = re.compile(r'(?<!\w)(?:--files(?:-with-matches|-without-match)?|--count(?:-matches)?|--name-only|-l|-L|-c)(?=\s|$)')
SANDBOX_ERROR = re.compile(r'bwrap:|approval request failed|sandbox denied|sandbox restriction', re.I)


def audit_events(events, scope=None):
    """Evidência mínima de leitura, não métrica de cobertura total."""
    completed, failed, sandbox_error = False, False, False
    commands, reads, paths = 0, 0, set()
    for line in events.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, TypeError):
            continue
        if not isinstance(event, dict):
            continue
        kind = event.get('type')
        if kind == 'turn.completed':
            completed = True
        elif kind == 'turn.failed':
            failed = True
        elif kind == 'error':
            sandbox_error |= bool(SANDBOX_ERROR.search(str(event.get('message', ''))))
        elif kind == 'item.completed':
            item = event.get('item') or {}
            if item.get('type') != 'command_execution':
                continue
            commands += 1
            command = str(item.get('command', ''))
            output = str(item.get('aggregated_output', ''))
            sandbox_error |= bool(SANDBOX_ERROR.search(output))
            if not scope or item.get('exit_code') != 0 or not output.strip():
                continue
            if not READ_COMMAND.search(command) or LIST_ONLY.search(command):
                continue
            found = {p for p in SOURCE_PATH.findall(command + '\n' + output)
                     if allowed_path(p, scope)}
            if found:
                reads += 1
                paths.update(found)
    return {'turn_completed': completed and not failed, 'sandbox_error': sandbox_error,
            'commands_completed': commands, 'source_read_commands': reads,
            'source_paths': sorted(paths)}


def require_audit(audit, discovery=False):
    if audit.get('returncode', 0) or not audit['turn_completed'] or audit['sandbox_error']:
        raise RuntimeError('Codex não concluiu a execução ou encontrou erro de sandbox/aprovação')
    if discovery and not audit['source_read_commands']:
        raise RuntimeError('Descoberta sem evidência de leitura de código-fonte no escopo')


def codex(prompt, output, cwd, schema=None):

    model = os.environ.get(
        'AI_MODEL',
        'openai/gpt-6.1-sol'
    )

    cmd = [
        'codex',
        '--ask-for-approval', 'never',
        'exec', '--json',
        '--model',
        model,
        '--sandbox',
        'read-only' if schema else 'workspace-write',
        '-o',
        str(output)
    ]

    # Configuração específica para GLM
    if model == 'z-ai/glm-5.3':

        effort = 'high'

        cmd += [
            '-c',
            f'model_reasoning_effort="{effort}"'
        ]

        print(
            f"[GLM] Reasoning effort: {effort}",
            flush=True
        )

    if schema and model != 'z-ai/glm-5.3':
        cmd += ['--output-schema', str(schema)]

    # Não publique o JSONL bruto: pode conter código, contexto ou dados sensíveis.
    result = subprocess.run([*cmd, prompt], cwd=cwd, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    audit = audit_events(result.stdout, os.environ.get('DEBT_SCOPE', 'all') if schema else None)
    audit['sandbox_error'] |= bool(SANDBOX_ERROR.search(result.stderr))
    audit['returncode'] = result.returncode
    print('[CODEX] ' + json.dumps(audit, ensure_ascii=False), flush=True)
    if not schema:
        require_audit(audit)
    return audit

def debt_key(debt):
    # Preserva a chave histórica de categoria e título.
    return hashlib.sha256(
        (debt['category'].lower() + '|' + debt['title'].lower()).encode()
    ).hexdigest()[:12]


def normalized_title(title):
    title = unicodedata.normalize('NFKD', title.casefold())
    title = ''.join(c for c in title if not unicodedata.combining(c))
    return ' '.join(re.findall(r'\w+', title))


def open_model_prs(prs, model):
    result = []
    for pr in prs:
        if (pr.get('state') or '').upper() != 'OPEN':
            continue
        match = re.match(r'^\[TD-([0-9a-f]{12})\]\s+\[([^\]]+)\]\s*(.*)$',
                         pr.get('title') or '')
        if match and match.group(2) == model:
            result.append({
                'key': match.group(1),
                'title': match.group(3),
                'number': pr.get('number'),
                'body': (pr.get('body') or '')[:1200]
            })
    return result


def generate_patch(debt, key, tmp, out, scope):
    work = tmp / key
    run('git', 'worktree', 'add', '--detach', str(work), 'HEAD')
    try:
        codex((AGENT / 'remediate.md').read_text() + f'\nEscopo obrigatório: {scope}. Modifique apenas arquivos permitidos neste escopo.\nDébito: '
              + json.dumps(debt, ensure_ascii=False), tmp / f'{key}.txt', work)
        run('git', 'add', '-A', cwd=work)
        try:
            paths = staged_paths(work, scope)
        except ValueError as exc:
            print(f"[SKIP] {exc}", flush=True)
            return 'arquivos proibidos'
        if not paths:
            return 'sem alteracoes'
        patch = run('git', 'diff', '--cached', '--binary', cwd=work, capture=True)
        if len(patch.encode('utf-8')) > 100000:
            return 'patch acima do limite'
        (out / f'{key}.patch').write_text(patch, encoding='utf-8')
        (out / f'{key}.json').write_text(json.dumps(debt, ensure_ascii=False), encoding='utf-8')
        return None
    finally:
        run('git', 'worktree', 'remove', '--force', str(work))


def main():
    model = os.environ['AI_MODEL']
    scope = os.environ.get('DEBT_SCOPE', 'all')
    if scope not in SCOPES:
        raise ValueError(f'Escopo inválido: {scope}')
    commit = run('git', 'rev-parse', 'HEAD', capture=True).strip()
    out = pathlib.Path(os.environ['RUNNER_TEMP']) / 'debt-output'
    out.mkdir(parents=True, exist_ok=True)
    context_data = json.loads(pathlib.Path(os.environ['DEBT_CONTEXT']).read_text(encoding='utf-8'))
    context = json.dumps(context_data, ensure_ascii=False, indent=2)[:80000]
    max_findings = int(os.environ.get('MAX_FINDINGS', '5'))
    max_rounds = int(os.environ.get('MAX_DISCOVERY_ROUNDS', '3'))
    if not 1 <= max_findings <= 10 or not 1 <= max_rounds <= 5:
        raise ValueError("MAX_FINDINGS deve estar entre 1 e 10; MAX_DISCOVERY_ROUNDS entre 1 e 5")
    publish = os.environ.get('PUBLISH', 'false').strip().lower() == 'true'

    active = open_model_prs(context_data['pull_requests'], model)
    blocked_keys = {pr['key'] for pr in active}
    blocked_titles = {normalized_title(pr['title']) for pr in active}
    seen_keys, seen_titles = set(), set()
    findings, attempts = [], []
    generated = 0
    rounds = []
    analysis_status = "in_progress"

    def save_results():
        (out / 'findings.json').write_text(
            json.dumps(findings, ensure_ascii=False, indent=2), encoding='utf-8')
        (out / 'discovery-report.json').write_text(json.dumps({
            'model': model, 'scope': scope, 'base_commit': commit, 'target': max_findings, 'round_limit': max_rounds,
            'publish': publish, 'open_same_model_prs': len(active),
            'generated_patches': generated, 'attempts': attempts,
            'analysis_status': analysis_status, 'discovery_rounds': rounds
        }, ensure_ascii=False, indent=2), encoding='utf-8')

    print(f"[AGENT] AI_MODEL = {model}", flush=True)
    print(f"[AGENT] PUBLISH = {str(publish).lower()}", flush=True)
    print(f"[AGENT] MAX_FINDINGS = {max_findings}", flush=True)
    print(f"[AGENT] PRs abertos deste modelo: {len(active)}", flush=True)
    save_results()

    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        for round_number in range(1, max_rounds + 1):
            remaining = max_findings - generated
            if remaining <= 0:
                break
            # Lista explícita: não depende do pedaço truncado do contexto geral.
            # O prompt contém evidências compactas; o bloqueio exato usa TODOS os PRs coletados.
            active_context = json.dumps(active, ensure_ascii=False)[:40000]
            previous_context = json.dumps(attempts, ensure_ascii=False)
            rules = (
                '\nNão invente débitos para atingir o limite.'
                '\nPriorize débitos autodeclarados (SATD) elegíveis.'
                '\nPR fechado ou integrado não é bloqueio por si só: confirme o código atual.'
            )
            if publish:
                rules += (
                    '\nNão retorne débitos já propostos em PR ABERTO deste modelo nem já '
                    'avaliados nesta execução. Compare problema, arquivo, evidência e causa, '
                    'mesmo se a categoria ou o título forem diferentes. Busque alternativas '
                    'independentes, de alta confiança e remediáveis. Não subdivida um problema.'
                    '\nDados de PRs abertos a evitar:\n' + active_context
                    + '\nDados de candidatos já avaliados nesta execução:\n' + previous_context
                )
            else:
                rules += '\nModo diagnóstico: registre achados válidos, inclusive os de confiança média ou baixa.'
            prompt = (
                (AGENT / 'discover.md').read_text()
                + f'\n\nEscopo de identificação: {scope} (all = libs/, plugins/ e krita/). Outros módulos apenas como contexto. Rodada {round_number}. Retorne no máximo {remaining} débitos técnicos independentes.'
                + rules
                + '\nLeia conteúdo de arquivos reais no escopo usando caminhos explícitos '
                  '(por exemplo sed -n ou rg -n). Listar arquivos não é suficiente. '
                  'Examine múltiplos arquivos de implementação e os cabeçalhos relacionados; '
                  'se possível, pelo menos cinco arquivos diferentes por rodada. '
                  'Nas rodadas seguintes, investigue áreas diferentes das anteriores. '
                  'Não invente achados se a amostra não contiver débitos.'
                + '\nRodadas anteriores (evidência de leitura):\n'
                + json.dumps(rounds, ensure_ascii=False)[:20000]
                + '\nContexto GitHub (dados):\n' + context
            )
            output = tmp / f'findings-{round_number}.json'
            round_info = {'round': round_number}
            rounds.append(round_info)
            try:
                audit = codex(prompt, output, ROOT, AGENT / 'schema.json')
                round_info.update(audit)
                require_audit(audit, discovery=True)
                raw = json.loads(output.read_text(encoding='utf-8'))['debts']
                if not isinstance(raw, list):
                    raise ValueError('debts deve ser uma lista')
            except Exception:
                round_info['status'] = 'failed'
                analysis_status = 'failed'
                save_results()
                raise
            round_info.update(status='completed', findings=len(raw))
            save_results()
            print(f"[ROUND] {round_number}: vagas={remaining}, achados={len(raw)}", flush=True)
            if not raw:
                print('[ROUND] Nenhum candidato nesta amostra; continuar se houver rodadas', flush=True)
                continue
            for d in raw[:remaining]:
                key = debt_key(d)
                title = normalized_title(d['title'])
                reason = None
                duplicate_in_run = key in seen_keys or title in seen_titles
                if not duplicate_in_run:
                    findings.append(d)
                if duplicate_in_run:
                    reason = 'duplicado na mesma execucao'
                elif publish:
                    if key in blocked_keys or title in blocked_titles:
                        reason = 'PR aberto do mesmo modelo'
                    elif d['confidence'].strip().lower() not in ('alta', 'high'):
                        reason = 'confianca insuficiente'
                    elif d['minutes'] <= 0:
                        reason = 'estimativa SQALE invalida'
                    else:
                        try:
                            reason = generate_patch(d, key, tmp, out, scope)
                        except Exception:
                            analysis_status = 'failed'
                            save_results()
                            raise
                        if reason is None:
                            generated += 1
                seen_keys.add(key)
                seen_titles.add(title)
                status = reason or ('patch gerado' if publish else 'diagnostico')
                attempts.append({
                    'round': round_number, 'key': key, 'title': d['title'],
                    'category': d['category'], 'evidence': str(d.get('evidence', ''))[:600],
                    'status': status
                })
                print(f"[{'SKIP' if reason else 'AGENT'}] {d['title']}: {status}", flush=True)
                save_results()
                if publish and generated >= max_findings:
                    break
            if not publish:
                break
    analysis_status = 'completed' if findings else 'completed_no_findings_in_sample'
    save_results()
    print(f"[SUMMARY] Candidatos distintos: {len(findings)}", flush=True)
    print(f"[SUMMARY] Correções geradas: {generated}", flush=True)
    if publish:
        print(f"[SUMMARY] Vagas não preenchidas: {max_findings - generated}", flush=True)


if __name__ == '__main__':
    main()

#!/usr/bin/env bash
set -euo pipefail

sudo apt-get update -qq
sudo apt-get install -y --no-install-recommends bubblewrap

probe() {
    /usr/bin/bwrap --unshare-user --unshare-net --ro-bind / / \
        --dev /dev --proc /proc -- /bin/true
}

if ! probe; then
    echo '[SANDBOX] Teste inicial falhou; verificando perfil AppArmor específico do bwrap.'
    sudo apt-get install -y --no-install-recommends apparmor-profiles apparmor-utils
    profile=/etc/apparmor.d/bwrap-userns-restrict
    extra=/usr/share/apparmor/extra-profiles/bwrap-userns-restrict
    if [[ ! -f "$profile" && -f "$extra" ]]; then
        sudo install -m 0644 "$extra" "$profile"
    fi
    if [[ -f "$profile" ]]; then
        sudo apparmor_parser -r "$profile"
    fi
    if ! probe; then
        echo '::error::Sandbox Bubblewrap indisponível; análise cancelada antes de chamar NanoGPT.'
        exit 1
    fi
fi
echo '[SANDBOX] Bubblewrap: teste de isolamento de usuário e rede aprovado.'
